"""End-to-end: a real ``Shadow`` sidecar, a real gate and egress, and a real
(``respx``-mocked) HTTP reply, proving the council's paid panel actually books
real tokens and real dollars for a non-free model -- never the zero this path
recorded before tonight.
"""
from __future__ import annotations

import httpx
import respx
from _jev_support import MON, build_rig

from tbot.llm.council_paid_models import PAID_COUNCIL_MODELS
from tbot.llm.council_paid_spend import USE
from tbot.llm.pinned import ENDPOINTS, Route
from tbot.llm.router import ModelSpec
from tbot.llm.spend import read_day_totals

CHAT_URL = ENDPOINTS[Route.CHAT]

DEEPSEEK = next(m for m in PAID_COUNCIL_MODELS if m.model_id == "deepseek/deepseek-v4.1-flash-1017")


def _real_reply(prompt_tokens: int, completion_tokens: int, cost: float) -> dict:
    return {
        "model": DEEPSEEK.model_id,
        "choices": [{"message": {"role": "assistant",
                                 "content": '{"verdict":"NO_OBJECTION","category":"NONE",'
                                            '"severity":"NONE","reason":""}'},
                    "finish_reason": "stop"}],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                 "cost": cost},
    }


def test_a_real_paid_call_books_real_tokens_and_the_providers_own_real_cost(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=None)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(
            200, json=_real_reply(271, 200, 0.000144)))
        status, content = rig.shadow._post_council_paid(
            DEEPSEEK, "a short redacted prompt", "paid-k1", MON)

    assert status == 200
    assert '"verdict":"NO_OBJECTION"' in content

    rows = read_day_totals(rig.data_dir / "llm_council_paid.sqlite3", MON)
    assert rows is not None
    model_row = rows.by_model[DEEPSEEK.model_id]
    assert model_row.settled == 1
    assert model_row.calls == 1
    assert model_row.tokens == 271 + 200           # the REAL usage, not the reserved worst case
    # The provider's own reported $0.000144 (144 micro-dollars) is larger than
    # this table's own computed figure for 271/200 tokens (102 micro-dollars),
    # so the larger, provider-reported figure is what must be booked -- never
    # the zero this path recorded before tonight, and never a smaller guess.
    assert model_row.usd_micro == 144
    assert model_row.usd_micro > 0


def test_a_free_model_through_the_same_post_council_entry_point_is_untouched(
        tmp_path, monkeypatch):
    """model.free routes through the pre-existing council_client.post_council
    path, which never touches the paid ledger at all -- confirmed by the file
    not even existing afterwards."""
    rig = build_rig(tmp_path, monkeypatch, now=None)
    free_model = ModelSpec("free/alpha:free", "openrouter", supports_json=True)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(
            200, json={"model": "free/alpha:free",
                      "choices": [{"message": {"role": "assistant",
                                               "content": '{"verdict":"NO_OBJECTION",'
                                                          '"category":"NONE","severity":"NONE"}'},
                                  "finish_reason": "stop"}],
                      "usage": {"prompt_tokens": 10, "completion_tokens": 5}}))
        status, _content = rig.shadow._post_council(
            free_model, "a short redacted prompt",
            _row_stub(), MON)
    assert status == 200
    assert not (rig.data_dir / "llm_council_paid.sqlite3").exists()


def _row_stub():
    import datetime as dt

    from tbot.llm.param_council_inputs import ProposedRow
    return ProposedRow(strategy="opening_drive", key="opening_drive_move_threshold",
                       current_value=0.01, proposed_value=0.012,
                       proposed_at=dt.datetime(2026, 10, 5, 8, 0, tzinfo=dt.UTC))


def test_a_refused_reservation_sends_nothing_to_the_wire(tmp_path, monkeypatch):
    """Once the dedicated ledger refuses (ceiling or backstop), the call must
    not be sent at all -- the gate, not a retry, decides, mirrored here for
    the dollar ledger instead of the admission gate."""
    rig = build_rig(tmp_path, monkeypatch, now=None)
    ledger = rig.shadow._council_paid_spend()
    # Exhaust the per-model day_calls backstop (100, tbot.llm.council_paid_spend
    # ._DAY_CALLS_PER_MODEL) directly against the SAME dedicated ledger
    # _post_council_paid will use, with the same model, before it ever runs.
    import datetime as dt

    from tbot.llm.council_paid_spend import reserve_call
    at = dt.datetime(MON.year, MON.month, MON.day, 9, 0, tzinfo=dt.UTC)
    for i in range(100):
        reserve_call(ledger, model=DEEPSEEK, call_key=f"prime-{i}",
                    market_date=MON.isoformat(), requested_at=at,
                    prompt_sha256=f"{i:064d}", prompt_chars=50,
                    est_prompt_tokens=1000, max_out_tokens=300)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(CHAT_URL).mock(return_value=httpx.Response(
            200, json=_real_reply(10, 5, 0.00001)))
        status, content = rig.shadow._post_council_paid(
            DEEPSEEK, "a short redacted prompt", "paid-refused", MON)
    assert status == 0
    assert content == ""
    assert route.call_count == 0


def test_a_200_with_empty_content_still_books_the_real_usage_not_zero(tmp_path, monkeypatch):
    """A model that burns its whole completion budget on hidden reasoning and
    returns no usable content still generated, and OpenRouter still billed
    for it -- CLAUDE.md section 2, unknown is not zero. Releasing this call's
    reservation at zero would under-book a real charge just because the
    content happened to be empty."""
    rig = build_rig(tmp_path, monkeypatch, now=None)
    empty_reply = {
        "model": DEEPSEEK.model_id,
        "choices": [{"message": {"role": "assistant", "content": None},
                    "finish_reason": "length"}],
        "usage": {"prompt_tokens": 50, "completion_tokens": 300, "cost": 0.00016},
    }
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(200, json=empty_reply))
        status, content = rig.shadow._post_council_paid(
            DEEPSEEK, "a short redacted prompt", "paid-empty", MON)
    assert status == 200
    assert content == ""
    rows = read_day_totals(rig.data_dir / "llm_council_paid.sqlite3", MON)
    model_row = rows.by_model[DEEPSEEK.model_id]
    assert model_row.settled == 1
    assert model_row.tokens == 50 + 300
    assert model_row.usd_micro == 160              # the provider's own reported $0.00016


def test_use_name_is_the_dedicated_council_paid_use():
    assert USE == "council_paid"
