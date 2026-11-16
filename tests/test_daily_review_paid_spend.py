"""Real cost tracking for the daily review's own paid fallback (``tbot.llm.
daily_review_paid_spend``): the exact ``SpendLedger``/``Reservation``/``Settlement``
mechanism the council's own paid panel already proved, on its OWN file, with its
own ceilings.
"""
from __future__ import annotations

import datetime as dt

from tbot.llm.council_paid_models import PAID_COUNCIL_MODELS
from tbot.llm.daily_review_paid_spend import (
    DAY_CEILING_USD_MICRO,
    FILENAME,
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
    return SpendLedger(tmp_path / FILENAME)


def _requested_at(day: dt.date) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, 12, 0, tzinfo=dt.UTC)


def test_the_file_is_its_own_never_the_councils_own_or_llm_sqlite3():
    assert FILENAME == "llm_daily_review_paid.sqlite3"


def test_reserve_computes_a_real_worst_case_from_the_models_own_price(tmp_path):
    """2000 prompt + 700 completion tokens at minimax's real $0.15/$0.6 per
    million: (2000*150_000 + 700*600_000) / 1e6 = 720 micro-dollars."""
    ledger = _ledger(tmp_path)
    result = reserve_call(
        ledger, model=MINIMAX, call_key="k1", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="a" * 64, prompt_chars=3500,
        est_prompt_tokens=2000, max_out_tokens=700)
    assert result.ok, result.detail
    rows = read_day_totals(tmp_path / FILENAME, MON)
    assert rows is not None
    model_row = rows.by_model[MINIMAX.model_id]
    assert model_row.reserved == 1
    assert model_row.usd_micro == 720


def test_reserve_then_settle_books_the_real_usage_not_the_reservation(tmp_path):
    ledger = _ledger(tmp_path)
    reserved = reserve_call(
        ledger, model=DEEPSEEK, call_key="k2", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="b" * 64, prompt_chars=900,
        est_prompt_tokens=2000, max_out_tokens=700)
    assert reserved.ok
    settle_call(ledger, "k2", disposition="SETTLED", http_status=200, outcome="OK",
               prompt_tokens=271, completion_tokens=200, reported_micro_usd=144,
               served_model=DEEPSEEK.model_id, latency_ms=800)
    rows = read_day_totals(tmp_path / FILENAME, MON)
    assert rows is not None
    model_row = rows.by_model[DEEPSEEK.model_id]
    assert model_row.settled == 1
    assert model_row.calls == 1
    assert model_row.usd_micro == 144


def test_a_refused_call_is_released_never_settled_at_a_cost(tmp_path):
    ledger = _ledger(tmp_path)
    reserve_call(
        ledger, model=GLM, call_key="k4", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="d" * 64, prompt_chars=50,
        est_prompt_tokens=2000, max_out_tokens=700)
    settle_call(ledger, "k4", disposition="RELEASED", http_status=429, outcome="REFUSED")
    rows = read_day_totals(tmp_path / FILENAME, MON)
    assert rows.by_model[GLM.model_id].released == 1
    assert rows.by_model[GLM.model_id].usd_micro == 0


# --------------------------------------------------------------- the ceilings
def test_limits_for_carries_the_stated_day_and_month_ceilings():
    limits = limits_for(MON)
    assert limits.day_usd_micro == DAY_CEILING_USD_MICRO == 100_000        # $0.10
    assert limits.month_usd_micro == MONTH_CEILING_USD_MICRO == 2_500_000  # $2.50


def test_the_ceilings_never_exceed_jevs_own():
    """MULTI-ROUND-DISCUSSION (9 Nov 2026) resized both ceilings to match -- not stay
    under -- Jev's own existing ceiling exactly, a deliberate choice stated in the
    module's own docstring: capped at parity with an already-accepted ceiling, never
    above it."""
    from tbot.config import DEFAULTS
    assert DEFAULTS["llm_day_ceiling_usd"] * 1_000_000 >= DAY_CEILING_USD_MICRO
    assert DEFAULTS["llm_month_ceiling_usd"] * 1_000_000 >= MONTH_CEILING_USD_MICRO


def test_the_ceilings_are_isolated_from_the_councils_own():
    """A second feature's paid fallback must never share the council's own paid-panel
    SPEND -- two unrelated features, two unrelated ledgers -- even though RUN-COUNCIL-NOW
    (15 Nov 2026) deliberately resized the council's own ceiling to match this module's
    own, so the two VALUES are now equal by design, not by accident. Isolation here means
    a separate ledger file (so one feature's spend can never silently eat into the
    other's remaining budget) and a constant each module defines for itself, never one
    imported from the other -- checked below by AST, not by a bare substring (both
    modules' own docstrings legitimately NAME the other module in prose), in place of
    the old value-inequality assertion that this equal-by-design change made the wrong
    check."""
    import ast
    import inspect

    from tbot.llm import council_paid_spend, daily_review_paid_spend
    from tbot.llm.council_paid_spend import FILENAME as COUNCIL_FILENAME
    assert FILENAME != COUNCIL_FILENAME

    def _imports_other(module, other_dotted: str) -> bool:
        tree = ast.parse(inspect.getsource(module))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                if any(n.name == other_dotted or n.name.startswith(other_dotted + ".")
                      for n in node.names):
                    return True
            elif isinstance(node, ast.ImportFrom) and node.module and (
                    node.module == other_dotted
                    or node.module.startswith(other_dotted + ".")):
                return True
        return False

    assert not _imports_other(daily_review_paid_spend, "tbot.llm.council_paid_spend"), (
        "this module must define its own ceiling, never import the council's")
    assert not _imports_other(council_paid_spend, "tbot.llm.daily_review_paid_spend"), (
        "the council must define its own ceiling, never import this module's")


def test_the_day_dollar_ceiling_refuses_once_it_is_reached(tmp_path):
    """minimax is the panel's most expensive model: 720 micro-dollars per
    worst-case call. $0.10 / 720 micro = 138.8, so the 139th reservation on the
    same market date must be refused."""
    ledger = _ledger(tmp_path)
    oks = 0
    last = None
    for i in range(200):
        last = reserve_call(
            ledger, model=MINIMAX, call_key=f"day-{i}", market_date=MON.isoformat(),
            requested_at=_requested_at(MON), prompt_sha256=f"{i:064d}", prompt_chars=50,
            est_prompt_tokens=2000, max_out_tokens=700)
        if last.ok:
            oks += 1
        else:
            break
    assert not last.ok
    assert last.refusal == "DAY_USD"
    assert oks == 138                            # floor(100_000 / 720) = 138


def test_a_refusal_on_one_market_date_does_not_follow_to_the_next(tmp_path):
    ledger = _ledger(tmp_path)
    for i in range(138):
        reserve_call(
            ledger, model=MINIMAX, call_key=f"d1-{i}", market_date=MON.isoformat(),
            requested_at=_requested_at(MON), prompt_sha256=f"{i:064d}", prompt_chars=50,
            est_prompt_tokens=2000, max_out_tokens=700)
    refused_more_today = reserve_call(
        ledger, model=MINIMAX, call_key="d1-extra", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="e" * 64, prompt_chars=50,
        est_prompt_tokens=2000, max_out_tokens=700)
    assert not refused_more_today.ok
    next_day = reserve_call(
        ledger, model=MINIMAX, call_key="d2-0", market_date=TUE.isoformat(),
        requested_at=_requested_at(TUE), prompt_sha256="f" * 64, prompt_chars=50,
        est_prompt_tokens=2000, max_out_tokens=700)
    assert next_day.ok, next_day.detail


def test_a_call_key_is_never_asked_twice(tmp_path):
    ledger = _ledger(tmp_path)
    first = reserve_call(
        ledger, model=GLM, call_key="dupe", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="g" * 64, prompt_chars=50,
        est_prompt_tokens=2000, max_out_tokens=700)
    assert first.ok
    second = reserve_call(
        ledger, model=GLM, call_key="dupe", market_date=MON.isoformat(),
        requested_at=_requested_at(MON), prompt_sha256="g" * 64, prompt_chars=50,
        est_prompt_tokens=2000, max_out_tokens=700)
    assert not second.ok
    assert second.refusal == "ALREADY_ASKED"


def test_use_is_isolated_from_the_free_tier_and_from_the_councils_own_use_name():
    assert USE == "daily_review_paid"
