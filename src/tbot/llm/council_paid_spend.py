"""Real dollar cost for the council's paid panel, booked through the exact same
mechanism already proven for Jev's own pinned paid calls -- never a parallel one.

``tbot.llm.gate.LiveGate`` reserves a worst case through ``SpendLedger.reserve``
before a pinned call is sent and settles the real usage through
``SpendLedger.settle`` after, in ``llm.sqlite3``. This module calls those exact
same :class:`~tbot.llm.spend.SpendLedger` methods, with the exact same
:class:`~tbot.llm.spend.Reservation`/:class:`~tbot.llm.spend.Settlement`/
:class:`~tbot.llm.spend.Limits` dataclasses -- but on its OWN file
(:data:`FILENAME`), not ``llm.sqlite3``, for a reason that is not cosmetic:

* ``LiveGate.settle``/``.release`` **never touch the spend ledger for a council
  ticket** (``Ticket.council``), by a design already locked in by an existing,
  merged test (``tests/test_param_council_admission.py::
  test_settling_a_council_ticket_never_touches_the_spend_ledger``) -- the
  council's admission path (``admit_council_call``) was built around a rotating
  FREE panel that "costs nothing", and that invariant must not be broken for the
  free panel this still also serves (``tbot.llm.shadow.Shadow._run_council``'s
  backup panel). A paid model's real cost is booked here instead, never by
  changing what a council ticket's settle does in the gate.
* ``llm.sqlite3``'s own ``day_usd_micro``/``month_usd_micro`` ceilings are
  **combined across every model in that file** (``tbot.llm.spend`` module
  docstring: "Dollars are COMBINED across both models"), which today means
  Jev's and MiMo's budget. Booking the council's paid panel into that same file
  would silently shrink Jev's own ceiling by whatever the council spent, and a
  golden-dict test over that file's exact totals (``tests/
  test_llm_gate_budget.py``, called out as fragile to additive changes) would
  need editing for an unrelated feature. A dedicated file gives the council's
  paid panel its own combined ceiling, isolated from Jev's, with zero risk to
  that file's own tests -- the identical reasoning :mod:`tbot.llm.shadow`
  already applied when it gave the free-tier request quota its own file
  (``llm_council_quota.sqlite3``) rather than reusing Jev's ``llm.sqlite3``.

The ceiling, and the arithmetic behind it. Original figures, 9 Nov 2026 (real prices
confirmed against the live OpenRouter listing that night), used 1000 reserved prompt
tokens and 300 completion tokens -- the latter already stale against the real
``COUNCIL_MAX_OUT_TOKENS`` (900, not 300; found while re-deriving this math, unrelated to
the change below). **Recomputed, 15 Nov 2026 (RUN-COUNCIL-NOW)**, for the full-context
override's real trade/market/trend text: ``param_council.MAX_PROMPT_CHARS`` is now 5000
(raised from 3600, itself raised from the original 2000 -- measured, not guessed: the true
worst case, 8 trades across all 4 live strategies plus a market line and a trend line, ran
to 4207 unclipped characters, ``tests/test_param_council_full_context_prompt.py``). 2200
reserved prompt tokens leaves real margin above that measured worst case's own token count
(~1982 via ``estimate_tokens``), combined with the real 900-token completion cap:

    deepseek/deepseek-v4.1-flash-1017: 2200*$0.006/1e6 + 900*$0.5/1e6   = $0.0004632
    z-ai/glm-5.3-flash:                2200*$0.0335/1e6 + 900*$0.083/1e6 = $0.0001484
    minimax/minimax-m3.1-flash:        2200*$0.15/1e6 + 900*$0.6/1e6    = $0.00087
    sum, all three asked once         = $0.0014816 per proposal reviewed

    tbot.learning.tier_promotion.TUNABLE_KEYS holds 9 keys across 4 strategies
    today (1 + 3 + 2 + 3); even the structural worst case of one pending
    proposal per key, every single day, is 9 * $0.0014816 = $0.0133/day.

:data:`DAY_CEILING_USD`, raised from $0.02 to **$0.10** -- `daily_review_paid_spend.py`'s
own existing tier, reused for a prompt of this same enriched shape, not a number invented
for this feature -- is about 7.5x that 9-key worst case, and now EQUALS Jev's own
``llm_day_ceiling_usd`` default (``tbot.config``), rather than sitting 5x below it as the
old, smaller ceiling did. :data:`MONTH_CEILING_USD`, raised from $0.50 to **$2.50**, keeps
the same 25:1 day:month ratio and now equals Jev's own ``llm_month_ceiling_usd`` too.
**Not claimed: this new, larger worst case has ever actually happened** -- it assumes
every one of the 9 keys has a fresh, never-reviewed proposal and every strategy has a full
8 trades of real history on the same day, which the cost-dedup mechanisms elsewhere in
this pipeline (``matches_reviewed_proposal``, the deterministic ``call_key``) make unlikely
in practice; this is the ceiling's own worst-case bound, not an expected daily cost. Both
are module constants, not settings-table rows: this is new, paper-only machinery with no
caller that can reach a real order (see :mod:`tbot.llm.shadow`'s own docstring on the
council), so there is no profile to pin; CLAUDE.md section 4's pattern of a prod-pinned,
settings-row-overridable dial does not apply to something nothing live calls yet either
way.

Once the ledger refuses (either ceiling hit, or any of the generic per-model/
per-day backstops below), a call is simply not sent -- the same "no answer",
never a retry or a workaround, every other failure in this panel already means.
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

FILENAME = "llm_council_paid.sqlite3"
"""Its own file, deliberately not ``llm.sqlite3`` -- see the module docstring."""

USE = "council_paid"
ROUTE = "chat"

DAY_CEILING_USD = 0.10
MONTH_CEILING_USD = 2.50
MONTH_WINDOW_SESSIONS = 21
"""The same month-window size ``tbot.llm.gate.LiveGate._limits`` already uses
for Jev's own month ceiling (``hours.last_sessions(day, 21)``)."""

# Generous backstops, not the controlling constraint (the dollar ceilings are):
# a call-count and token-count safety net per model per day, sized well above
# any realistic use of three fixed, hand-picked models reviewing nine tunable
# keys, so they exist as defence in depth rather than as a limit anyone is
# expected to approach.
_DAY_CALLS_PER_MODEL = 100
_DAY_TOKENS_PER_MODEL = 2_000_000
_MAX_ATTEMPTS = 1
"""No retry, no fail-over: a failure is simply "did not answer", matching every
other call this panel makes (``tbot.llm.council_client.post_council``'s own
docstring)."""


def _micro(dollars: float) -> int:
    return round(dollars * 1_000_000)


DAY_CEILING_USD_MICRO = _micro(DAY_CEILING_USD)
MONTH_CEILING_USD_MICRO = _micro(MONTH_CEILING_USD)


def limits_for(day: dt.date) -> Limits:
    """The caps one reservation against the dedicated paid-council ledger is
    checked against. ``month_dates`` mirrors ``LiveGate._limits``'s own
    21-trading-day window exactly."""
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
    rejected before generation (never retried), mirroring ``LiveGate._settle``'s
    own reading of the same two outcomes for a pinned call."""
    ledger.settle(call_key, Settlement(
        disposition=disposition, http_status=http_status, outcome=outcome[:64],
        prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
        reported_micro_usd=reported_micro_usd, served_model=served_model,
        latency_ms=latency_ms))


def paid_ledger_path(data_dir: str | Path) -> Path:
    return Path(data_dir) / FILENAME
