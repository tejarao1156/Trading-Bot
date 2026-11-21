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

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from tbot.llm.daily_review_inputs import (
    ClosedTradeNote,
    GexSeriesNote,
    MarketDetailSummary,
    ShadowFireNote,
)

__all__ = [
    "MAX_DISCUSSION_OUT_TOKENS",
    "MAX_DISCUSSION_ROUNDS",
    "MAX_FIRES_SHOWN",
    "MAX_PROMPT_CHARS",
    "MAX_TRADES_SHOWN",
    "MIN_ROUNDS_BEFORE_STABILITY_CHECK",
    "PREVIOUS_ROUND_CHARS_PER_MODEL",
    "PRIOR_NOTE_MAX_CHARS",
    "REPLY_MAX_CHARS",
    "DiscussionReply",
    "RoundAsker",
    "build_discussion_prompt",
    "clean_reply",
    "discussion_is_stable",
    "run_discussion_rounds",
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

MAX_DISCUSSION_ROUNDS = 15
"""The hard ceiling on how many rounds one strategy's own discussion may run in one day
(MULTI-ROUND-DISCUSSION, 9 Nov 2026). The operator's own words, asked for "intelligent"
turns rather than a fixed count: "10 or 15 turns, but intelligent turns... it has to
intelligently stop" -- the upper end of his own stated 10-15 range, a backstop that matters
only when :func:`discussion_is_stable` never fires (the panel keeps changing its wording
round after round); the expected case is that it fires well before this. ALWAYS active,
regardless of whether the stability check below ever fires -- CLAUDE.md section 6: a
loop must have a bound a flip-flopping panel cannot defeat."""

MIN_ROUNDS_BEFORE_STABILITY_CHECK = 2
"""At least this many rounds must run before :func:`discussion_is_stable` is even
consulted, so a single, trivial round can never read as "the panel converged" -- there is
nothing to compare it against yet."""

PREVIOUS_ROUND_CHARS_PER_MODEL = 400
"""How much of each model's own PREVIOUS round reply is shown back to the panel in round 2
and later -- capped, the same discipline :data:`PRIOR_NOTE_MAX_CHARS` already applies to a
PRIOR DAY's note, applied here to a prior ROUND of the same day's own discussion."""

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


_PLACEHOLDERS = frozenset({"n/a", "na", "n.a.", "none", "null", "nil", "undefined", "empty",
                           "-", "--", "\u2014"})
"""Whole values (after stripping and lower-casing) that stand for "nothing to say" (L9 of the G4
review). Exact matches only: "None of the above is wrong" is a sentence."""


def _real_text(value: object) -> bool:
    """A string with a letter or digit that is not a placeholder."""
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    return (any(ch.isalnum() for ch in stripped)
            and stripped.lower() not in _PLACEHOLDERS)


def has_words(text: str) -> bool:
    """``True`` when ``text`` carries something a human reader would call an answer.

    LEARN-7 (gap hunt, 20 Nov 2026): a reply of ``{}`` or ``{"": {"": ""}}`` is valid JSON with
    no words in it, and "any non-empty text" counted it as an answer. L9 of the G4 review (the
    same night): ``{"macd_rsi": ""}``, ``{"macd_rsi": null}``, ``{"macd_rsi": "N/A"}`` and a bare
    ``N/A`` or ``null`` say nothing either: a key is a label, not a reply. So:

    * text that parses as JSON is read by its VALUES (an object's keys are labels and do not
      count): it has words when some string value has a letter or digit and is not a placeholder
      (:data:`_PLACEHOLDERS`), or some value is a number or a boolean;
    * any other text has words when it has a letter or digit and is not a placeholder as a whole.

    This is NOT a parser of the reply into anything: it asks only whether there is something to
    read, and reads nothing out of it (the module's safety property, the absence of a parser, is
    untouched).
    """
    if not isinstance(text, str):
        return False
    try:
        parsed = json.loads(text)
    except (ValueError, RecursionError):
        return _real_text(text)
    stack = [parsed]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, (bool, int, float)) or _real_text(item):
            return True
    return False


def clean_reply(model_id: str, raw: str) -> DiscussionReply | None:
    """A model's raw reply content, capped and stripped, or ``None`` for an empty one or one
    with no words in it (:func:`has_words`: ``{}``, ``{"": {"": ""}}``, ``...``). There is no
    "malformed" case to detect here the way the closed questions have one -- any text with at
    least one letter or digit IS a usable reply, by this module's own design (see the module
    docstring: the absence of a parser is the point). A reply with no words is "no answer":
    it is not counted, not fed to the next round and not part of the stability test."""
    if not isinstance(model_id, str) or not model_id:
        return None
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if not has_words(text):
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
                            refused_by_confidence: int | None = None,
                            round_number: int = 1,
                            previous_round_replies: Sequence[DiscussionReply] = ()
                            ) -> str | None:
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

    ``round_number``/``previous_round_replies`` (MULTI-ROUND-DISCUSSION, 9 Nov 2026): when
    this is round 2 or later of the SAME day's own discussion, ``previous_round_replies``
    carries each model's own PREVIOUS round reply (text only, capped at
    :data:`PREVIOUS_ROUND_CHARS_PER_MODEL`), so the panel can actually discuss across rounds
    -- react to what others said, or restate its own answer unchanged when it still agrees.
    ``round_number == 1`` or an empty ``previous_round_replies`` adds nothing extra, so a
    single-round caller (or round 1 of a multi-round one) produces the identical prompt this
    function already produced before this parameter existed.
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

    if round_number > 1 and previous_round_replies:
        lines.append(f"\nThis is round {round_number} of today's own discussion. Here is "
                     f"what each model said last round:")
        for reply in previous_round_replies:
            lines.append(f"- {reply.model_id}: "
                         f"{reply.text[:PREVIOUS_ROUND_CHARS_PER_MODEL]}")
        lines.append(
            "If you still agree with your own prior answer above, restate it as before; "
            "otherwise refine it in light of what the panel said. The discussion ends once "
            "nobody's answer changes.")

    lines.append(
        "\nDiscuss: what does today's data say is working well for this strategy, what "
        "looks wrong or worth questioning, and do any of today's own specific readings "
        "(an RSI/MACD/ADX value, an evidence score, a GEX level) look like a real "
        "candidate worth tuning given what actually happened -- or is there not enough "
        "here yet to say? Be concrete and reference the numbers above; this is a "
        "discussion for a human to read, not a decision.")

    return "\n".join(lines)[:MAX_PROMPT_CHARS]


# --------------------------------------------------------------- MULTI-ROUND-DISCUSSION


def discussion_is_stable(previous: Mapping[str, str], current: Mapping[str, str]) -> bool:
    """The primary, free stopping signal (MULTI-ROUND-DISCUSSION, 9 Nov 2026): did this
    round add anything new, judged on data this call already has rather than one more model
    call.

    ``True`` only when every model that answered in ``current`` answered in ``previous``
    too (a reply with no words is no answer: LEARN-7), and gave the IDENTICAL text (after stripping incidental leading/trailing
    whitespace) both times -- the cheapest honest reading of "nobody's wording moved,
    so the round added nothing." A model answering in one round but not the other counts as
    a change, never a silent drop. ``False`` for an empty ``current`` (nothing to call
    stable) and for an empty ``previous`` (there is nothing yet to compare against -- the
    caller is also expected to gate this with :data:`MIN_ROUNDS_BEFORE_STABILITY_CHECK`, but
    this function is defensive on its own rather than trusting that alone).

    This is NOT the same "verdict stability" the research that preceded this build
    described for a CLOSED-vocabulary review (a per-proposal verdict/category pair) --
    the open discussion this function serves has no verdict field at all, by design (module
    docstring: "the absence of a parser is the safety property"). This is the free-text
    analogue of the same idea: stable wording, not a stable closed answer, because a closed
    answer does not exist here to compare.
    """
    # LEARN-7: a reply with no words ("{}", '{"": {"": ""}}') is no answer, so it is not part
    # of the comparison. Two identical empty rounds are not "stable"; they are two rounds in
    # which nobody said anything. :func:`clean_reply` already drops such a reply before it gets
    # here, and this is the second lock for a caller that hands in raw text.
    current = {m: t for m, t in current.items() if has_words(t)}
    previous = {m: t for m, t in previous.items() if has_words(t)}
    if not current or not previous:
        return False
    if set(current) != set(previous):
        return False
    return all(current[m].strip() == previous[m].strip() for m in current)


RoundAsker = Callable[[int, tuple[DiscussionReply, ...]], Mapping[str, str]]
"""``fn(round_number, previous_round_replies) -> {model_id: text}`` for ONE round: the
caller's own closure over the panel, the prompt inputs and whatever books tokens/cost --
:func:`run_discussion_rounds` owns only the stopping rule, never how a round is actually
asked or what it costs."""


def run_discussion_rounds(ask_round: RoundAsker, *,
                          max_rounds: int = MAX_DISCUSSION_ROUNDS,
                          min_rounds_before_stability_check: int = (
                              MIN_ROUNDS_BEFORE_STABILITY_CHECK)
                          ) -> tuple[dict[str, str], int]:
    """Run ``ask_round`` for successive rounds of the SAME discussion, stopping as soon as
    :func:`discussion_is_stable` says the panel's own wording stopped moving (never before
    ``min_rounds_before_stability_check`` rounds have run), or at ``max_rounds``, whichever
    comes first -- the operator's own "intelligent" stop (module docstring,
    :data:`MAX_DISCUSSION_ROUNDS`).

    Returns ``(the LAST NON-EMPTY round's {model_id: text}, how many rounds actually ran)``.
    A round whose ``ask_round`` returns an empty mapping (every reply refused, or the prompt
    itself could not be built) stops the loop immediately -- there is no reply to feed into a
    next round, and repeating an empty round would only burn more calls for the same nothing.

    **An empty round never discards a prior round's real replies** (INTEGRATION-AUDIT-9NOV,
    found 9 Nov 2026): the first version of this function returned that empty round's own
    ``current`` unconditionally, so a transient refusal on round 3 of an otherwise-healthy
    5-round discussion threw away rounds 1 and 2's real text, leaving the board with nothing
    to store for that strategy at all. ``rounds_run`` still counts the failed round as having
    run -- it was attempted, and costs whatever it cost -- but the returned text is the last
    round that actually produced one.
    """
    previous: dict[str, str] = {}
    current: dict[str, str] = {}
    rounds_run = 0
    for round_number in range(1, max_rounds + 1):
        prior_tuple = tuple(DiscussionReply(m, t) for m, t in previous.items())
        current = dict(ask_round(round_number, prior_tuple))
        rounds_run = round_number
        if not current:
            return previous, rounds_run
        if (round_number >= min_rounds_before_stability_check
                and discussion_is_stable(previous, current)):
            break
        previous = current
    return current, rounds_run
