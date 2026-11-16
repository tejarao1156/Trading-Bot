"""Real cost tracking for the council's paid panel (``tbot.llm.
council_paid_spend``): the exact ``SpendLedger``/``Reservation``/``Settlement``
mechanism already proven for Jev's own pinned paid calls, on its own file, with
its own, much lower, day/month ceiling.
"""
from __future__ import annotations

import datetime as dt

from tbot.llm.council_paid_models import PAID_COUNCIL_MODELS
from tbot.llm.council_paid_spend import (
    DAY_CEILING_USD_MICRO,
    MONTH_CEILING_USD_MICRO,
    USE,
    limits_for,
    reserve_call,
    settle_call,
)
from tbot.llm.spend import SpendLedger, read_day_totals

MON = dt.date(2026, 10, 5)      # a real trading Monday (tests/_llm_gate_support.py)
TUE = dt.date(2026, 10, 6)

_BY_ID = {m.model_id: m for m in PAID_COUNCIL_MODELS}
DEEPSEEK = _BY_ID["deepseek/deepseek-v4.1-flash-1017"]
GLM = _BY_ID["z-ai/glm-5.3-flash"]
MINIMAX = _BY_ID["minimax/minimax-m3.1-flash"]


def _ledger(tmp_path):
    return SpendLedger(tmp_path / "llm_council_paid.sqlite3")


def _requested_at(day: dt.date) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, 12, 0, tzinfo=dt.UTC)


def test_reserve_computes_a_real_worst_case_from_the_models_own_price(tmp_path):
    """1000 prompt + 300 completion tokens at minimax's real $0.15/$0.6 per
    million: (1000*150_000 + 300*600_000) / 1e6 = 330 micro-dollars, rounded up."""
    ledger = _ledger(tmp_path)
    result = reserve_call(
        ledger, model=MINIMAX, call_key="k1", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="a" * 64, prompt_chars=1000,
        est_prompt_tokens=1000, max_out_tokens=300)
    assert result.ok, result.detail
    rows = read_day_totals(tmp_path / "llm_council_paid.sqlite3", MON)
    assert rows is not None
    model_row = rows.by_model[MINIMAX.model_id]
    assert model_row.reserved == 1
    assert model_row.usd_micro == 330


def test_reserve_then_settle_books_the_real_usage_not_the_reservation(tmp_path):
    """The reservation is a worst case (1000 prompt + 300 completion tokens);
    the settle must book what the provider actually reported for the real
    271-prompt/200-completion call (the task's own real test figures:
    $0.000144, i.e. 144 micro-dollars), never stay pinned at the worst case."""
    ledger = _ledger(tmp_path)
    reserved = reserve_call(
        ledger, model=DEEPSEEK, call_key="k2", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="b" * 64, prompt_chars=900,
        est_prompt_tokens=1000, max_out_tokens=300)
    assert reserved.ok
    # Worst case: ceil((1000*6_000 + 300*500_000) / 1e6) = 156 micro-dollars.
    settle_call(ledger, "k2", disposition="SETTLED", http_status=200, outcome="OK",
               prompt_tokens=271, completion_tokens=200, reported_micro_usd=144,
               served_model=DEEPSEEK.model_id, latency_ms=800)
    rows = read_day_totals(tmp_path / "llm_council_paid.sqlite3", MON)
    assert rows is not None
    model_row = rows.by_model[DEEPSEEK.model_id]
    assert model_row.settled == 1
    assert model_row.calls == 1
    # computed from the real token counts at this table's own static price =
    # ceil((271*6_000 + 200*500_000) / 1e6) = 102 micro; the provider's own
    # reported 144 is larger, so max(computed, reported) books 144, never the
    # smaller figure -- and 144 is itself well under the 156-micro worst-case
    # reservation, proving the settle is real usage, not the pinned worst case.
    assert model_row.usd_micro == 144
    assert model_row.usd_micro < 156


def test_settle_books_the_providers_own_figure_when_it_is_the_larger_one(tmp_path):
    ledger = _ledger(tmp_path)
    reserve_call(
        ledger, model=GLM, call_key="k3", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="c" * 64, prompt_chars=50,
        est_prompt_tokens=1000, max_out_tokens=300)
    # A tiny computed cost (GLM is cheap) but the provider reports something
    # larger -- CLAUDE.md section 2: the provider's own figure is never
    # second-guessed down; max(computed, reported) must win.
    settle_call(ledger, "k3", disposition="SETTLED", http_status=200, outcome="OK",
               prompt_tokens=10, completion_tokens=5, reported_micro_usd=5_000,
               served_model=GLM.model_id)
    rows = read_day_totals(tmp_path / "llm_council_paid.sqlite3", MON)
    assert rows.by_model[GLM.model_id].usd_micro == 5_000


def test_a_refused_call_is_released_never_settled_at_a_cost(tmp_path):
    ledger = _ledger(tmp_path)
    reserve_call(
        ledger, model=GLM, call_key="k4", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="d" * 64, prompt_chars=50,
        est_prompt_tokens=1000, max_out_tokens=300)
    settle_call(ledger, "k4", disposition="RELEASED", http_status=429, outcome="REFUSED")
    rows = read_day_totals(tmp_path / "llm_council_paid.sqlite3", MON)
    assert rows.by_model[GLM.model_id].released == 1
    assert rows.by_model[GLM.model_id].usd_micro == 0


# --------------------------------------------------------------- the ceilings


def test_limits_for_carries_the_stated_day_and_month_ceilings():
    """Raised from $0.02/$0.50 to $0.10/$2.50 (RUN-COUNCIL-NOW, 15 Nov 2026) --
    daily_review_paid_spend's own existing tier, reused for a prompt of this same
    enriched shape, not a number invented for this feature."""
    limits = limits_for(MON)
    assert limits.day_usd_micro == DAY_CEILING_USD_MICRO == 100_000        # $0.10
    assert limits.month_usd_micro == MONTH_CEILING_USD_MICRO == 2_500_000  # $2.50


def test_the_ceilings_stay_at_or_under_jevs_own(tmp_path):
    """CLAUDE.md-style honesty check: the panel's ceilings must never exceed what Jev's
    own paid calls already respect (tbot.config defaults). Raised to `>=`
    (RUN-COUNCIL-NOW, 15 Nov 2026) -- the new ceiling now EQUALS Jev's own ($0.10/$2.50,
    the same tier daily_review_paid_spend already uses), not strictly under it; mirrors
    tests/test_daily_review_paid_spend.py's own identical `>=` check for the same reason."""
    from tbot.config import DEFAULTS
    assert DEFAULTS["llm_day_ceiling_usd"] * 1_000_000 >= DAY_CEILING_USD_MICRO
    assert DEFAULTS["llm_month_ceiling_usd"] * 1_000_000 >= MONTH_CEILING_USD_MICRO


def test_the_day_dollar_ceiling_refuses_once_it_is_reached(tmp_path):
    """At the new $0.10 ceiling, minimax's own small worst-case call (330 micro at
    1000/300 tokens) would need 304 reservations to reach it -- MORE than this
    ledger's separate, pre-existing per-model call-count cap (_DAY_CALLS_PER_MODEL =
    100), which would refuse with USE_CAP first and never actually exercise the
    dollar ceiling this test is about. Found while raising the ceiling
    (RUN-COUNCIL-NOW, 15 Nov 2026) -- not something the ceiling raise should silently
    paper over. Fix: bigger (still realistic) per-call token counts, so the dollar
    ceiling is reached in 88 reservations, well under the 100-call cap.
    4000 prompt + 900 completion tokens = 1140 micro/call;
    floor(100_000 / 1140) = 87, so the 88th reservation must be refused."""
    ledger = _ledger(tmp_path)
    oks = 0
    last = None
    for i in range(95):
        last = reserve_call(
            ledger, model=MINIMAX, call_key=f"day-{i}", market_date=MON.isoformat(),
            requested_at=_requested_at(MON), prompt_sha256=f"{i:064d}", prompt_chars=50,
            est_prompt_tokens=4000, max_out_tokens=900)
        if last.ok:
            oks += 1
        else:
            break
    assert not last.ok
    assert last.refusal == "DAY_USD"
    assert oks == 87                             # floor(100_000 / 1140) = 87


def test_a_refusal_on_one_market_date_does_not_follow_to_the_next(tmp_path):
    """The day ceiling resets at the next market date -- the SAME property
    Jev's own day ceiling already has (tbot.llm.spend is date-scoped, never a
    rolling counter). Uses the same 4000/900-token-per-call sizing as
    test_the_day_dollar_ceiling_refuses_once_it_is_reached, for the same reason
    (RUN-COUNCIL-NOW, 15 Nov 2026): at the new $0.10 ceiling, the old small
    1000/300 sizing never reaches the dollar ceiling within the separate
    100-calls-per-model cap."""
    ledger = _ledger(tmp_path)
    for i in range(87):
        reserve_call(
            ledger, model=MINIMAX, call_key=f"d1-{i}", market_date=MON.isoformat(),
            requested_at=_requested_at(MON), prompt_sha256=f"{i:064d}", prompt_chars=50,
            est_prompt_tokens=4000, max_out_tokens=900)
    refused_more_today = reserve_call(
        ledger, model=MINIMAX, call_key="d1-extra", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="e" * 64, prompt_chars=50,
        est_prompt_tokens=4000, max_out_tokens=900)
    assert not refused_more_today.ok
    assert refused_more_today.refusal == "DAY_USD"
    next_day = reserve_call(
        ledger, model=MINIMAX, call_key="d2-0", market_date=TUE.isoformat(),
        requested_at=_requested_at(TUE), prompt_sha256="f" * 64, prompt_chars=50,
        est_prompt_tokens=4000, max_out_tokens=900)
    assert next_day.ok, next_day.detail


def test_a_call_key_is_never_asked_twice(tmp_path):
    """Idempotent on the deterministic call key, exactly like every other
    write in this repository (CLAUDE.md section 6)."""
    ledger = _ledger(tmp_path)
    first = reserve_call(
        ledger, model=GLM, call_key="dupe", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="g" * 64, prompt_chars=50,
        est_prompt_tokens=1000, max_out_tokens=300)
    assert first.ok
    second = reserve_call(
        ledger, model=GLM, call_key="dupe", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="g" * 64, prompt_chars=50,
        est_prompt_tokens=1000, max_out_tokens=300)
    assert not second.ok
    assert second.refusal == "ALREADY_ASKED"


def test_use_is_isolated_from_the_free_tier_and_from_jevs_own_use_names():
    assert USE == "council_paid"
