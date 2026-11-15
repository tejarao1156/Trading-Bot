"""Real dollar cost for the daily review's paid fallback, booked through the exact
same mechanism already proven for the council's own paid panel -- never a parallel
one.

The operator's own confirmed instruction (9 Nov 2026), asked directly whether the
daily review should fall back to paid models when the free ones fail: "Yes, fall
back to paid models when free ones fail" -- cost accepted explicitly, "a few cents a
day at most." Tonight's real run found the free panel (:class:`~tbot.llm.router.
FreeFirstRouter`) answered 0 of 32 real calls (8 questions x 4 models) with a usable
reply -- the same free-tier unreliability CLAUDE.md's own COUNCIL-9NOV entry already
recorded for the parameter council's panel, which is why that panel's own fallback
(:mod:`tbot.llm.council_paid_models`, :mod:`tbot.llm.council_paid_spend`) already
exists. This module gives the daily review's own fallback the IDENTICAL dollar
bookkeeping, on its OWN file, for the exact two reasons :mod:`tbot.llm.
council_paid_spend`'s own module docstring already gives for keeping the council's
paid panel off ``llm.sqlite3``:

* ``LiveGate.settle``/``.release`` never touch the spend ledger for a council
  ticket (``Ticket.council``) -- the daily review's own admission
  (``admit_council_call``, the same lighter gate the council and the daily review's
  free panel already share) was built around a free panel that "costs nothing",
  and that invariant must not be broken here either. A paid fallback's real cost is
  booked here instead, never by changing what settling a daily-review ticket does
  in the gate.
* ``llm.sqlite3``'s own ceilings are combined across every model in that file
  (Jev's and MiMo's budget today); booking this fallback into that file would
  silently shrink Jev's own ceiling by whatever the daily review spent. A dedicated
  file gives this fallback its own combined ceiling, isolated from Jev's AND from
  the council's own paid-panel ceiling (:data:`tbot.llm.council_paid_spend.
  FILENAME` is a different file from this module's own :data:`FILENAME`) --
  two unrelated features' paid fallbacks must not silently share one budget either,
  the identical reasoning that keeps this file separate from both.

The ceiling, and the arithmetic behind it (9 Nov 2026, the same real OpenRouter
prices :mod:`tbot.llm.council_paid_models` already confirmed that night):

    worst case per call = 2000 reserved prompt tokens (generous: this review asks
    three different questions, and the largest of the three,
    :func:`tbot.llm.daily_review_discussion.build_discussion_prompt`, caps at 4000
    characters -- twice the two closed questions' own
    ``tbot.llm.daily_review.MAX_PROMPT_CHARS`` of 2000 -- and
    ``tbot.llm.prompt_shape.estimate_tokens`` is "never below bytes/3", so a plain-
    English 4000-character prompt estimates to roughly 1300-1400 tokens; 2000 leaves
    real margin) + 700 completion tokens (``tbot.llm.daily_review_discussion.
    MAX_DISCUSSION_OUT_TOKENS``, the largest of this review's three questions' own
    caps -- the two closed questions cap at ``tbot.llm.daily_review.
    REVIEW_MAX_OUT_TOKENS`` = 300, smaller)

    deepseek/deepseek-v4.1-flash-1017:  2000*$0.006/1e6 + 700*$0.5/1e6  = $0.000362
    z-ai/glm-5.3-flash:                 2000*$0.0335/1e6 + 700*$0.083/1e6 = $0.0001251
    minimax/minimax-m3.1-flash:         2000*$0.15/1e6 + 700*$0.6/1e6   = $0.00072
    sum, all three asked once          = $0.0012071 per question whose free panel
                                          came back with zero usable answers

    Four strategies (opening_drive, macd_rsi, long_term, strategy_space), up to
    three questions each (trades_reasonable, funnel_too_strict -- skipped only for
    strategy_space, discussion) is at most 11 questions a day; the structural worst
    case of every strategy asking every question, every single day, with the free
    panel failing every single time, rounds up to 12 * $0.0012071 = $0.0145/day.

**Resized for MULTI-ROUND-DISCUSSION (9 Nov 2026).** The open discussion question above
can now run up to :data:`tbot.llm.daily_review_discussion.MAX_DISCUSSION_ROUNDS` (15)
rounds a day, per strategy, instead of one -- the per-round per-call cost above is
UNCHANGED (the same prompt-char cap and the same ``MAX_DISCUSSION_OUT_TOKENS``; only the
round COUNT changes), so the structural worst case is recomputed, not re-derived from
scratch:

    trades_reasonable: 4 strategies x 1 round                       =  4 question-rounds
    funnel_too_strict: 3 strategies (skips strategy_space) x 1 round =  3 question-rounds
    discussion:        4 strategies x up to 15 rounds                = 60 question-rounds
    total, every strategy, every question, every round, free panel
    failing on EVERY one, all day                                   = 67 question-rounds

    67 * $0.0012071 = $0.0809/day structural worst case

This worst case already assumes the stability stopping rule
(:func:`tbot.llm.daily_review_discussion.discussion_is_stable`) never once fires across 15
rounds, for all four strategies, every single day -- the panel's own wording would have to
keep changing indefinitely, which is the rare tail, not the expected case (the expected case
is a handful of rounds before the panel settles). :data:`DAY_CEILING_USD` (**$0.10**) sits
about 1.24x above that structural worst case -- a smaller margin than the single-round
ceiling's own 4x, a deliberate choice stated plainly rather than glossed over: the hard
ceiling of 15 rounds is ALREADY a conservative worst-case bound (every round needing the
paid fallback, every single day), so a further 4x on top of an already-extreme assumption
would put the ceiling well past the operator's own accepted "a few cents a day at most."
$0.10/day is chosen to match, not undercut, Jev's own ``llm_day_ceiling_usd`` default
(**$0.10**, ``tbot.config``) exactly -- this fallback is capped at parity with an existing,
already-accepted ceiling, never above it. :data:`MONTH_CEILING_USD` (**$2.50**) keeps the
same 25:1 day:month ratio the council's own paid-panel ledger already uses ($0.02 : $0.50),
and matches Jev's own ``llm_month_ceiling_usd`` ($2.50) for the identical reason. Both
remain module constants, not settings-table rows, for the identical reason
:mod:`tbot.llm.council_paid_spend`'s own are not: this is paper-only machinery with no
caller that can reach a real order (see :mod:`tbot.llm.daily_review_cannot_reach_the_live_
desk`'s own import-closure test, extended to cover this module), so there is no profile to
pin. **Not claimed:** this resize is explicitly flagged in this build's own report as
exceeding "a few cents" in the strictest reading of the operator's own words (10-12 cents,
not 1-5) -- the real constraint kept is "no higher than an already-accepted ceiling," since
the alternative (an unbounded resize, or silently leaving the old $0.06 ceiling to refuse
most multi-round discussions before they could ever run) was worse in both directions
named in this build's own brief.

Once the ledger refuses (either ceiling hit, or any of the generic per-model/per-day
backstops below), a call is simply not sent -- the same "no answer", never a retry
or a workaround, every other failure in this review already means.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from tbot.llm import hours
from tbot.llm.council_paid_models import rate_micro_per_mtok
from tbot.llm.router import ModelSpec
from tbot.llm.spend import Limits, Reservation, ReserveResult, Settlement, SpendLedger

__all__ = [
    "DAY_CEILING_USD",
    "DAY_CEILING_USD_MICRO",
    "FILENAME",
    "MONTH_CEILING_USD",
    "MONTH_CEILING_USD_MICRO",
    "MONTH_WINDOW_SESSIONS",
    "USE",
    "limits_for",
    "reserve_call",
    "settle_call",
]

FILENAME = "llm_daily_review_paid.sqlite3"
"""Its own file, deliberately not ``llm.sqlite3`` and not :data:`tbot.llm.
council_paid_spend.FILENAME` -- see the module docstring."""

USE = "daily_review_paid"
ROUTE = "chat"

DAY_CEILING_USD = 0.10
MONTH_CEILING_USD = 2.50
MONTH_WINDOW_SESSIONS = 21
"""The same month-window size ``tbot.llm.gate.LiveGate._limits``/``tbot.llm.
council_paid_spend.limits_for`` already use (``hours.last_sessions(day, 21)``)."""

# Generous backstops, not the controlling constraint (the dollar ceilings are):
# a call-count and token-count safety net per model per day, sized well above any
# realistic use of three fixed, hand-picked models answering at most 67 daily-review
# question-rounds (MULTI-ROUND-DISCUSSION, 9 Nov 2026: up to 15 rounds of the open
# discussion for each of 4 strategies, plus the two closed questions' own 7 -- see the
# module docstring's recomputed arithmetic), so they exist as defence in depth rather
# than as a limit anyone is expected to approach. Bumped from 100 to 200 the same night:
# at the OLD $0.06 ceiling the dollar cap bound first at 83 calls, well under the old
# 100-call backstop; at the resized $0.10 ceiling the dollar cap binds at 138 calls, so
# the call-count backstop must sit above that or it would become the controlling
# constraint instead of the dollar ceiling the module's own docstring states is in
# charge.
_DAY_CALLS_PER_MODEL = 200
_DAY_TOKENS_PER_MODEL = 2_000_000
_MAX_ATTEMPTS = 1
"""No retry, no fail-over: a failure is simply "did not answer", matching every
other call this fallback makes (``tbot.llm.council_client.post_council_metered``'s
own docstring)."""


def _micro(dollars: float) -> int:
    return round(dollars * 1_000_000)


DAY_CEILING_USD_MICRO = _micro(DAY_CEILING_USD)
MONTH_CEILING_USD_MICRO = _micro(MONTH_CEILING_USD)


def limits_for(day: dt.date) -> Limits:
    """The caps one reservation against the dedicated daily-review-paid ledger is
    checked against. ``month_dates`` mirrors ``LiveGate._limits``'s/``tbot.llm.
    council_paid_spend.limits_for``'s own 21-trading-day window exactly."""
    month_dates = tuple(d.isoformat() for d in hours.last_sessions(day, MONTH_WINDOW_SESSIONS))
    return Limits(
        use_cap=_DAY_CALLS_PER_MODEL, max_attempts=_MAX_ATTEMPTS,
        day_calls=_DAY_CALLS_PER_MODEL, day_tokens=_DAY_TOKENS_PER_MODEL,
        day_usd_micro=DAY_CEILING_USD_MICRO, month_usd_micro=MONTH_CEILING_USD_MICRO,
        month_dates=month_dates)


def reserve_call(ledger: SpendLedger, *, model: ModelSpec, call_key: str, market_date: str,
                  requested_at: dt.datetime, prompt_sha256: str, prompt_chars: int,
                  est_prompt_tokens: int, max_out_tokens: int) -> ReserveResult:
    """Reserve one call's worst case before it is sent. ``ReserveResult.ok`` is
    ``False`` once a ceiling or a backstop is reached; the caller must not send
    the request when it is."""
    rate_in, rate_out = rate_micro_per_mtok(model)
    reserved_micro = -(-(est_prompt_tokens * rate_in + max_out_tokens * rate_out) // 1_000_000)
    reservation = Reservation(
        call_key=call_key, market_date=market_date, model_id=model.model_id,
        route=ROUTE, use=USE, prompt_version="", attempt=1, requested_at=requested_at,
        reserved_micro_usd=reserved_micro, reserved_tokens=est_prompt_tokens + max_out_tokens,
        est_prompt_tokens=est_prompt_tokens, rate_in_micro=rate_in, rate_out_micro=rate_out,
        reasoning="off", temperature=0.0, max_tokens=max_out_tokens,
        prompt_sha256=prompt_sha256, prompt_chars=prompt_chars)
    return ledger.reserve(reservation, limits_for(dt.date.fromisoformat(market_date)))


def settle_call(ledger: SpendLedger, call_key: str, *, disposition: str,
                 http_status: int | None = None, outcome: str = "",
                 prompt_tokens: int | None = None, completion_tokens: int | None = None,
                 reported_micro_usd: int | None = None, served_model: str | None = None,
                 latency_ms: int | None = None) -> None:
    """Close a reservation made by :func:`reserve_call`. ``disposition`` is
    ``"SETTLED"`` for a usable 200, ``"RELEASED"`` for anything refused or
    rejected before generation (never retried), mirroring ``tbot.llm.
    council_paid_spend.settle_call``'s own reading of the same two outcomes."""
    ledger.settle(call_key, Settlement(
        disposition=disposition, http_status=http_status, outcome=outcome[:64],
        prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
        reported_micro_usd=reported_micro_usd, served_model=served_model,
        latency_ms=latency_ms))


def paid_ledger_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / FILENAME
