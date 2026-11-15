"""Token tracking for the daily review (the operator's own words, 9 Nov 2026: "just keep
a track of the tokens as well. We have to use that less number.").

Two layers, each tested on its own:

* ``tbot.llm.daily_review_client.post_review`` reads the provider's own reported
  ``usage.prompt_tokens``/``usage.completion_tokens`` off a real HTTP reply (``respx``
  stands in for OpenRouter, the same tool ``tests/test_param_council_client.py`` already
  uses for the council's own calls) -- ``None``, never ``0``, when the reply carried no
  usage block (CLAUDE.md section 2: unknown is not zero).
* ``tbot.llm.daily_review_board``'s ``day_entry``/``day_token_total``/``rolling_token_total``
  accumulate a day's calls, and several days, correctly -- a missing day contributes
  nothing (never guessed), and the rolling window is exactly the most recent N day
  entries the board actually holds.
"""
from __future__ import annotations

import datetime as dt

import httpx
import respx
from _llm_gate_support import build_rig

from tbot.llm import daily_review_board as drb
from tbot.llm.daily_review_client import post_review
from tbot.llm.pinned import ENDPOINTS, Route
from tbot.llm.router import ModelSpec

CHAT_URL = ENDPOINTS[Route.CHAT]
MODEL = ModelSpec("free/alpha:free", "openrouter", supports_json=True)


def _reply(content: str, *, usage: dict | None = None) -> dict:
    body = {"model": "free/alpha:free",
            "choices": [{"message": {"role": "assistant", "content": content},
                        "finish_reason": "stop"}]}
    if usage is not None:
        body["usage"] = usage
    return body


def test_post_review_reads_the_providers_own_reported_token_counts(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(
            200, json=_reply('{"verdict":"NO_OBJECTION"}',
                             usage={"prompt_tokens": 123, "completion_tokens": 45})))
        from tbot.llm.council_client import build_egress
        egress = build_egress(rig.gate, "shadow-key", timeout_s=5.0)
        try:
            reply = post_review(egress, MODEL, "hello", call_key="k1", max_out_tokens=200)
        finally:
            egress.close()
    assert reply.status == 200
    assert reply.input_tokens == 123
    assert reply.output_tokens == 45


def test_post_review_reports_unknown_not_zero_tokens_when_usage_is_absent(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(
            return_value=httpx.Response(200, json=_reply('{"verdict":"NO_OBJECTION"}')))
        from tbot.llm.council_client import build_egress
        egress = build_egress(rig.gate, "shadow-key", timeout_s=5.0)
        try:
            reply = post_review(egress, MODEL, "hello", call_key="k2", max_out_tokens=200)
        finally:
            egress.close()
    assert reply.status == 200
    assert reply.input_tokens is None
    assert reply.output_tokens is None


def test_post_review_reports_no_tokens_on_a_non_200(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    with respx.mock(assert_all_called=True) as mock:
        mock.post(CHAT_URL).mock(return_value=httpx.Response(429, text="rate limited"))
        from tbot.llm.council_client import build_egress
        egress = build_egress(rig.gate, "k", timeout_s=5.0)
        try:
            reply = post_review(egress, MODEL, "x", call_key="k3", max_out_tokens=200)
        finally:
            egress.close()
    assert reply.status == 429
    assert reply.content == ""
    assert reply.input_tokens is None
    assert reply.output_tokens is None


def _day(market_date, *, in_tok, out_tok, calls):
    return drb.day_entry(market_date=market_date, reviewed_at=dt.datetime(
        market_date.year, market_date.month, market_date.day, 16, 5, tzinfo=dt.UTC),
        strategies=[], input_tokens=in_tok, output_tokens=out_tok, calls=calls)


def test_day_token_total_reads_one_days_entry_and_nothing_else():
    day1 = dt.date(2026, 11, 3)
    day2 = dt.date(2026, 11, 4)
    days = [_day(day1, in_tok=100, out_tok=50, calls=4), _day(day2, in_tok=200, out_tok=80,
                                                              calls=6)]
    assert drb.day_token_total(days, day1) == (100, 50)
    assert drb.day_token_total(days, day2) == (200, 80)


def test_day_token_total_is_none_not_zero_for_a_day_with_no_entry():
    days = [_day(dt.date(2026, 11, 3), in_tok=100, out_tok=50, calls=4)]
    assert drb.day_token_total(days, dt.date(2026, 11, 4)) is None


def test_rolling_token_total_sums_exactly_the_window_it_actually_holds():
    base = dt.date(2026, 11, 1)
    days = [_day(base + dt.timedelta(days=i), in_tok=10, out_tok=5, calls=1)
           for i in range(10)]
    as_of = base + dt.timedelta(days=9)
    total_in, total_out = drb.rolling_token_total(days, as_of=as_of, trading_days=7)
    assert (total_in, total_out) == (70, 35)       # the most recent 7 of the 10 entries

    total_in_all, total_out_all = drb.rolling_token_total(days, as_of=as_of, trading_days=0)
    assert (total_in_all, total_out_all) == (100, 50)


def test_rolling_token_total_ignores_entries_after_as_of():
    base = dt.date(2026, 11, 1)
    days = [_day(base, in_tok=10, out_tok=5, calls=1),
           _day(base + dt.timedelta(days=5), in_tok=999, out_tok=999, calls=1)]
    total_in, total_out = drb.rolling_token_total(days, as_of=base, trading_days=7)
    assert (total_in, total_out) == (10, 5)


def test_rolling_token_total_does_not_abort_on_a_malformed_days_token_block():
    base = dt.date(2026, 11, 1)
    good = _day(base, in_tok=10, out_tok=5, calls=1)
    bad = {"market_date": (base + dt.timedelta(days=1)).isoformat(), "tokens": "not a dict"}
    total_in, total_out = drb.rolling_token_total(
        [good, bad], as_of=base + dt.timedelta(days=1), trading_days=7)
    assert (total_in, total_out) == (10, 5)


def test_day_entry_and_board_round_trip_preserve_the_token_total(tmp_path):
    day = dt.date(2026, 11, 9)
    entry = drb.day_entry(market_date=day, reviewed_at=dt.datetime(2026, 11, 9, 16, 5,
                                                                   tzinfo=dt.UTC),
                          strategies=[], input_tokens=321, output_tokens=117, calls=8)
    path = tmp_path / "board.json"
    drb.write_board(path, [entry], now=dt.datetime(2026, 11, 9, 16, 5, tzinfo=dt.UTC))
    days = drb.read_board(path)
    assert days is not None
    assert drb.day_token_total(days, day) == (321, 117)
