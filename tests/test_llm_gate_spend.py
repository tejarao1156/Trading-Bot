"""What the model layer spends is summed from rows, reserved before the send, and
never booked as free.

Build group L1 LLM-GATE, the spend half. Every figure is an integer number of
micro-dollars; every test is named after the mistake it prevents and was
mutation-proven.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import types

import httpx
import pytest
import respx
from _llm_gate_support import (
    CHAT_URL,
    JEV,
    MIMO,
    MON,
    build_rig,
    chat_reply_body,
    chat_request,
    egress_request,
    et,
    read_rows,
    settings,
)

from tbot.llm import hours
from tbot.llm.budget import compute_plan
from tbot.llm.client import OpenRouterClient, ReplyStatus
from tbot.llm.gate import Disposition, LiveGate, Refusal, SettleInfo
from tbot.llm.hours import Use
from tbot.llm.spend import (
    Limits,
    LlmDbError,
    Reservation,
    SpendLedger,
    estimate_ratio,
    open_llm_db,
    read_day_totals,
)
from tbot.market_calendar import session_for

CHRISTMAS_EVE = dt.date(2026, 12, 24)


def _client(rig, timeout_s: float = 5.0) -> OpenRouterClient:
    return OpenRouterClient("k", rig.gate, timeout_s=timeout_s)


def _send(rig, request=None, timeout_s: float = 5.0):
    client = _client(rig, timeout_s)
    try:
        return client.send(request or chat_request())
    finally:
        client.close()


def _reservation(key: str, *, at: dt.datetime, micro: int = 317, tokens: int = 100,
                 model: str = MIMO, use: str = "CANARY", attempt: int = 1,
                 day: str = "2026-10-05") -> Reservation:
    return Reservation(
        call_key=key, market_date=day, model_id=model, route="chat", use=use,
        prompt_version="v1", attempt=attempt, requested_at=at, reserved_micro_usd=micro,
        reserved_tokens=tokens, est_prompt_tokens=50, rate_in_micro=435_000,
        rate_out_micro=870_000, reasoning="off", temperature=0.0, max_tokens=24,
        prompt_sha256="b" * 64, prompt_chars=10)


def _limits(**over) -> Limits:
    base = {"use_cap": 100, "max_attempts": 5, "day_calls": 10**6, "day_tokens": 10**9,
            "day_usd_micro": 10**9, "month_usd_micro": 10**9, "month_dates": ("2026-10-05",)}
    return Limits(**{**base, **over})


# ------------------------------------------------------------------ the market date
def test_the_model_budget_day_rolled_at_utc_midnight(tmp_path, monkeypatch):
    """At 21:00 Eastern the UTC date is already tomorrow. A refusal written then
    belongs to the Eastern market date, or the day's tally splits in two at 20:00."""
    evening = et(21, 0)
    assert evening.astimezone(dt.UTC).date() == dt.date(2026, 10, 6)
    rig = build_rig(tmp_path, monkeypatch, now=evening)
    assert rig.gate.admit(egress_request()).refusal is Refusal.NOT_RTH
    rows = rig.rows()
    assert [r["market_date"] for r in rows] == ["2026-10-05"]
    with sqlite3.connect(rig.path) as conn:
        assert conn.execute("SELECT market_date FROM llm_refusal_tally").fetchall() == \
            [("2026-10-05",)]
    totals = read_day_totals(rig.path, dt.date(2026, 10, 5))
    assert totals is not None and totals.refusals == {"NOT_RTH": 1}
    assert read_day_totals(rig.path, dt.date(2026, 10, 6)).refusals == {}


@respx.mock
def test_a_reply_after_the_close_was_booked_twice_or_not_at_all(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(15, 29, 59))

    def after_the_close(request):
        rig.clock.set(et(16, 0, 30))            # the reply lands half a minute after the bell
        return httpx.Response(200, json=chat_reply_body())

    respx.post(CHAT_URL).mock(side_effect=after_the_close)
    reply = _send(rig, chat_request(call_key="late-1"))
    assert reply.status is ReplyStatus.OK and reply.late is True

    rows = rig.rows("call_key='late-1'")
    assert len(rows) == 1 and rows[0]["state"] == "SETTLED" and rows[0]["late"] == 1
    assert rows[0]["market_date"] == "2026-10-05", "booked under the day it was SENT"
    settled = rows[0]["settled_micro_usd"]
    # Settling again is a no-op: the row is neither doubled nor rewritten.
    ticket = types.SimpleNamespace(call_key="late-1", market_date=MON, model_id=MIMO,
                                   route=None, use=Use.NEWS, listing=False,
                                   breaker_key=("openrouter.ai", "chat"),
                                   reserved_micro_usd=282)
    rig.gate.settle(ticket, SettleInfo(Disposition.SETTLED, http_status=200,
                                       prompt_tokens=9999, completion_tokens=9999))
    again = rig.rows("call_key='late-1'")[0]
    assert again["settled_micro_usd"] == settled and again["prompt_tokens"] == 58
    assert len(rig.rows()) == 1


# --------------------------------------------------------------------- restarts
def test_a_restart_refilled_the_days_model_budget(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    # The day's row is write-once: a higher configuration cannot replace it.
    higher = compute_plan(session_for(MON), settings(llm_cap_drive=50), 0, market_date=MON)
    assert rig.ledger.write_plan(higher, now=et(8, 50), clock=lambda: et(8, 50)) is False
    assert rig.ledger.read_plan(MON).caps["DRIVE"] == 8
    for i in range(8):
        assert rig.gate.admit(egress_request(use=Use.DRIVE, call_key=f"d{i}")).ok
    assert rig.gate.admit(egress_request(use=Use.DRIVE, call_key="d8")).refusal is \
        Refusal.USE_CAP

    # The process restarts: a new ledger on the same file, a new gate, even a
    # higher configuration. Nothing is refilled, because nothing was ever a counter.
    rig.ledger.close()
    fresh = SpendLedger(rig.path)
    rig.set_settings(llm_cap_drive=50)
    gate = LiveGate(lambda: rig.box[0], fresh, rig.breaker, fresh.read_plan,
                    lambda: True, rig.kill_file)
    assert gate.admit(egress_request(use=Use.DRIVE, call_key="d9")).refusal is Refusal.USE_CAP
    assert len(read_rows(rig.path)) == 10, "eight reserved rows and two refusals"
    # RESERVED rows of the earlier process are swept to UNKNOWN only when stale, and
    # still count at their reservation.
    totals = read_day_totals(rig.path, MON)
    assert totals.by_model[MIMO].calls == 8


def test_the_model_budget_ran_out_and_the_layer_kept_calling(tmp_path, monkeypatch, caplog):
    rig = build_rig(tmp_path, monkeypatch)
    rig.set_settings(llm_day_ceiling_calls=3)          # tightened after the plan was written
    for i in range(3):
        assert rig.gate.admit(egress_request(use=Use.NEWS, call_key=f"n{i}")).ok
    with caplog.at_level(logging.WARNING, logger="tbot.llm.gate"):
        for i in range(3, 6):
            assert rig.gate.admit(egress_request(call_key=f"n{i}")).refusal is Refusal.DAY_CALLS
    warnings = [r for r in caplog.records if "budget exhausted" in r.message]
    assert len(warnings) == 1, "one WARNING for the day, not one per refused call"

    # Sticky: a reservation given back lowers the sum, and the day does not re-open.
    assert rig.ledger.release("n0", "RECHECK_REFUSED")
    assert rig.gate.admit(egress_request(call_key="after-release")).refusal is Refusal.DAY_CALLS
    rig.set_settings()                                  # nor does a loosened configuration
    assert rig.gate.admit(egress_request(call_key="after-config")).refusal is Refusal.DAY_CALLS
    with sqlite3.connect(rig.path) as conn:
        assert conn.execute("SELECT n FROM llm_refusal_tally WHERE reason='DAY_CALLS'"
                            ).fetchone()[0] == 5
    refused = rig.rows("state='REFUSED'")
    assert {r["refusal"] for r in refused} == {"DAY_CALLS"} and len(refused) == 5


@respx.mock
def test_a_credit_exhausted_provider_was_retried_after_a_restart(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    respx.post(CHAT_URL).mock(return_value=httpx.Response(
        402, json={"error": {"code": 402, "message": "Insufficient credits"}}))
    reply = _send(rig, chat_request(call_key="pay-1"))
    assert reply.status is ReplyStatus.HTTP_ERROR and reply.http_status == 402
    assert rig.rows("call_key='pay-1'")[0]["state"] == "RELEASED"

    rig.ledger.close()
    fresh = SpendLedger(rig.path)
    gate = LiveGate(lambda: rig.box[0], fresh, rig.breaker, fresh.read_plan,
                    lambda: True, rig.kill_file)
    admission = gate.admit(egress_request(call_key="pay-2"))
    assert (admission.ok, admission.refusal) == (False, Refusal.ACCOUNT_PAUSED)
    assert "CREDIT_EXHAUSTED" in admission.detail


# ---------------------------------------------------------- unknown is not zero
@respx.mock
def test_an_abandoned_model_request_was_booked_as_free(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    release = threading.Event()

    def slow(request):
        release.wait(5.0)
        return httpx.Response(200, json=chat_reply_body())

    respx.post(CHAT_URL).mock(side_effect=slow)
    client = _client(rig, timeout_s=0.3)
    try:
        reply = client.send(chat_request(call_key="slow-1"))
        assert reply.status is ReplyStatus.TIMEOUT
        row = rig.rows("call_key='slow-1'")[0]
        assert row["state"] == "RESERVED", "an abandoned request is not a free one"
        totals = read_day_totals(rig.path, MON)
        assert totals.by_model[MIMO].calls == 1 and totals.by_model[MIMO].usd_micro == 282

        # The late reply still settles it, once.
        release.set()
        for _ in range(100):
            if rig.rows("call_key='slow-1'")[0]["state"] == "SETTLED":
                break
            time.sleep(0.05)
        assert rig.rows("call_key='slow-1'")[0]["state"] == "SETTLED"
    finally:
        release.set()
        client.close()

    # A request that never heard back at all becomes UNKNOWN at the next boot, still
    # counted at its reservation, and is never sent again.
    stale = SpendLedger(tmp_path / "stale.sqlite3")
    stale.reserve(_reservation("orphan", at=et(10, 0).astimezone(dt.UTC)), _limits())
    stale.close()
    rig.clock.set(et(10, 5))            # more than twice the call timeout later
    boot = SpendLedger(tmp_path / "stale.sqlite3")
    assert read_rows(tmp_path / "stale.sqlite3")[0]["state"] == "UNKNOWN"
    assert boot.reserve(_reservation("orphan", at=et(10, 5)), _limits()).refusal == \
        "ALREADY_ASKED"
    assert read_day_totals(tmp_path / "stale.sqlite3", MON).by_model[MIMO].usd_micro == 317


@respx.mock
def test_a_missing_usage_block_booked_zero_dollars(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    body = chat_reply_body()
    del body["usage"]
    respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json=body))
    assert _send(rig).status is ReplyStatus.OK
    row = rig.rows()[0]
    assert row["state"] == "SETTLED" and row["usage_missing"] == 1
    assert row["settled_micro_usd"] == row["reserved_micro_usd"] == 282
    assert row["reported_micro_usd"] is None, "the provider's own figure is NULL, never 0.0"
    totals = read_day_totals(rig.path, MON)
    assert totals.by_model[MIMO].unpriced == 1 and totals.by_model[MIMO].usd_micro == 282
    assert totals.by_model[MIMO].tokens == 624, "booked at the reservation: 600 in + 24 out"


@respx.mock
def test_a_garbled_usage_block_is_unreadable_usage(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    body = chat_reply_body(usage={"prompt_tokens": "n/a", "completion_tokens": None})
    respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json=body))
    assert _send(rig).status is ReplyStatus.OK
    row = rig.rows()[0]
    assert row["usage_missing"] == 1 and row["settled_micro_usd"] == 282


# ---------------------------------------------------------------- concurrency
def _slow_decision(monkeypatch, seconds: float) -> None:
    """Widen the gap between "I read the total" and "I wrote my row" so that a
    missing lock or transaction cannot be missed by luck."""
    original = SpendLedger._decide

    def slow(self, conn, r, limits):
        result = original(self, conn, r, limits)
        time.sleep(seconds)
        return result

    monkeypatch.setattr(SpendLedger, "_decide", slow)


def test_four_concurrent_calls_exceeded_the_day_cap(tmp_path, monkeypatch):
    ledger = SpendLedger(tmp_path / "llm.sqlite3")
    _slow_decision(monkeypatch, 0.05)
    results: list = []
    barrier = threading.Barrier(4)

    def attempt(i: int) -> None:
        barrier.wait()
        results.append(ledger.reserve(
            _reservation(f"c{i}", at=et(10, 0).astimezone(dt.UTC)), _limits(use_cap=2)))

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r.ok for r in results) == [False, False, True, True]
    assert {r.refusal for r in results if not r.ok} == {"USE_CAP"}
    assert len(read_rows(tmp_path / "llm.sqlite3")) == 2


def test_two_processes_each_read_zero_and_both_spent_the_cap(tmp_path, monkeypatch):
    """Two connections to one file, with no Python lock shared between them: only
    SQLite's own write lock stands between them and a cap of one spent twice."""
    path = tmp_path / "llm.sqlite3"
    first, second = SpendLedger(path), SpendLedger(path)
    _slow_decision(monkeypatch, 0.05)
    results: dict[str, object] = {}
    barrier = threading.Barrier(2)

    def attempt(name: str, ledger: SpendLedger) -> None:
        barrier.wait()
        results[name] = ledger.reserve(
            _reservation(name, at=et(10, 0).astimezone(dt.UTC)), _limits(use_cap=1))

    threads = [threading.Thread(target=attempt, args=(n, led))
               for n, led in (("a", first), ("b", second))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    outcomes = sorted(str(r.refusal) for r in results.values())
    # The loser WAITED for the winner's commit and then read it: a clean USE_CAP. A
    # deferred transaction instead loses a snapshot race and answers LEDGER_BUSY.
    assert outcomes == ["None", "USE_CAP"], outcomes
    assert len(read_rows(path)) == 1


def test_a_second_process_sees_the_first_processs_rows(tmp_path):
    path = tmp_path / "llm.sqlite3"
    ledger = SpendLedger(path)
    assert ledger.reserve(_reservation("parent", at=et(10, 0).astimezone(dt.UTC)),
                          _limits(use_cap=1)).ok
    ledger.close()
    child = (
        "import datetime as dt, sys\n"
        "from tbot.llm.spend import Limits, Reservation, SpendLedger\n"
        "ledger = SpendLedger(sys.argv[1])\n"
        "at = dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC)\n"
        "r = Reservation('child', '2026-10-05', 'xiaomi/mimo-v2.6-pro', 'chat', 'CANARY',"
        " 'v1', 1, at, 317, 100, 50, 435000, 870000, 'off', 0.0, 24, 'c'*64, 5)\n"
        "limits = Limits(1, 5, 10**6, 10**9, 10**9, 10**9, ('2026-10-05',))\n"
        "print(ledger.reserve(r, limits).refusal)\n")
    done = subprocess.run([sys.executable, "-c", child, str(path)], capture_output=True,
                          text=True, timeout=120, check=False)
    assert done.stdout.strip() == "USE_CAP", (done.stdout, done.stderr)


# ------------------------------------------------------------------ integer money
def test_summing_fractions_of_a_cent_as_floats_drifted_the_daily_total(tmp_path):
    path = tmp_path / "llm.sqlite3"
    conn = open_llm_db(path)
    with conn:
        conn.execute("BEGIN")
        for i in range(10_000):
            conn.execute(
                "INSERT INTO llm_call (call_key, market_date, model_id, route, use, "
                "requested_at_utc, state, reserved_micro_usd, reserved_tokens) "
                "VALUES (?, '2026-10-05', ?, 'chat', 'NEWS', '2026-10-05T14:00:00.000000Z',"
                " 'RESERVED', 317, 10)", (f"k{i}", MIMO))
        conn.execute("COMMIT")
    conn.close()
    totals = read_day_totals(path, MON)
    assert totals.usd_micro == 3_170_000 == 10_000 * 317, "an exact integer, not a float"
    assert isinstance(totals.usd_micro, int)

    # The boundary is exact: a ceiling one micro-dollar short refuses, equal admits.
    ledger = SpendLedger(path)
    now = et(10, 0).astimezone(dt.UTC)
    refused = ledger.reserve(_reservation("edge-1", at=now, micro=317, day="2026-10-05"),
                             _limits(day_usd_micro=3_170_316, use_cap=10**6))
    assert refused.refusal == "DAY_USD"
    admitted = ledger.reserve(_reservation("edge-2", at=now, micro=317, day="2026-10-05"),
                              _limits(day_usd_micro=3_170_317, use_cap=10**6))
    assert admitted.ok

    # Every money and token column is an integer column.
    with sqlite3.connect(path) as check:
        columns = {r[1]: r[2] for r in check.execute("PRAGMA table_info(llm_call)")}
        budget = {r[1]: r[2] for r in check.execute("PRAGMA table_info(llm_budget_day)")}
    for name, kind in {**columns, **budget}.items():
        if any(word in name for word in ("micro", "usd", "tokens", "calls")):
            assert kind == "INTEGER", f"{name} is {kind}"


@respx.mock
def test_a_price_change_at_the_provider_was_budgeted_at_the_old_price(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    # 500 in and 20 out at the pinned price is 235 micro-dollars; the provider
    # reports 249, six percent more, because its price or its routing changed.
    usage = {"prompt_tokens": 500, "completion_tokens": 20, "cost": 0.000249}
    respx.post(CHAT_URL).mock(return_value=httpx.Response(
        200, json=chat_reply_body(usage=usage)))
    assert _send(rig, chat_request(call_key="drift-1")).status is ReplyStatus.OK
    row = rig.rows("call_key='drift-1'")[0]
    assert (row["reported_micro_usd"], row["settled_micro_usd"]) == (249, 249)
    assert row["over_reservation"] == 0, "inside the 282 reserved: only the price drifted"
    assert rig.states()["model/xiaomi/mimo-v2.6-pro/PRICE_DRIFT"]
    assert rig.gate.admit(egress_request(call_key="drift-2")).refusal is Refusal.MODEL_PAUSED


@respx.mock
def test_a_reported_price_inside_five_percent_is_not_drift(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    usage = {"prompt_tokens": 500, "completion_tokens": 20, "cost": 0.000240}   # +2.1%
    respx.post(CHAT_URL).mock(return_value=httpx.Response(
        200, json=chat_reply_body(usage=usage)))
    assert _send(rig, chat_request(call_key="ok-1")).status is ReplyStatus.OK
    assert rig.rows("call_key='ok-1'")[0]["settled_micro_usd"] == 240
    assert rig.states() == {}


@respx.mock
def test_reasoning_tokens_were_billed_and_not_counted(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    usage = {"prompt_tokens": 100, "completion_tokens": 40,
             "completion_tokens_details": {"reasoning_tokens": 500}}
    respx.post(CHAT_URL).mock(return_value=httpx.Response(
        200, json=chat_reply_body(usage=usage)))
    assert _send(rig).status is ReplyStatus.OK
    row = rig.rows()[0]
    # 100 in at 435,000 and 500 (the larger of 40 and 500) out at 870,000.
    assert row["settled_micro_usd"] == -(-(100 * 435_000 + 500 * 870_000) // 1_000_000) == 479
    assert row["reasoning_tokens"] == 500
    assert read_day_totals(rig.path, MON).by_model[MIMO].tokens == 100 + 500


@respx.mock
def test_a_paid_request_carried_no_price_ceiling(tmp_path, monkeypatch):
    """No ``max_price`` is sent: its field is unverified. The price ceiling is the
    reservation, taken at the pinned price BEFORE the request leaves, and the
    settle check after it."""
    rig = build_rig(tmp_path, monkeypatch)
    seen: dict = {}

    def watch(request):
        seen["body"] = request.content.decode()
        seen["rows"] = rig.rows()
        return httpx.Response(200, json=chat_reply_body())

    respx.post(CHAT_URL).mock(side_effect=watch)
    assert _send(rig).status is ReplyStatus.OK
    assert "max_price" not in seen["body"]
    assert [(r["state"], r["reserved_micro_usd"]) for r in seen["rows"]] == [("RESERVED", 282)]
    assert rig.rows()[0]["state"] == "SETTLED"


@respx.mock
def test_a_dns_failure_was_booked_as_a_model_request(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    for i, error in enumerate((httpx.ConnectError("no route"), httpx.ConnectTimeout("slow"),
                               httpx.PoolTimeout("pool"))):
        respx.post(CHAT_URL).mock(side_effect=error)
        reply = _send(rig, chat_request(call_key=f"dns-{i}"))
        assert reply.status is ReplyStatus.TRANSPORT
        assert rig.rows(f"call_key='dns-{i}'")[0]["state"] == "RELEASED"
    assert read_day_totals(rig.path, MON).by_model[MIMO].calls == 0
    assert rig.breaker.until(("openrouter.ai", "chat")) is not None, "three failures opened it"
    rig.breaker.record_success(("openrouter.ai", "chat"))

    # A read timeout is different: the request left, so it is still booked.
    respx.post(CHAT_URL).mock(side_effect=httpx.ReadTimeout("no answer"))
    _send(rig, chat_request(call_key="read-1"))
    assert rig.rows("call_key='read-1'")[0]["state"] == "RESERVED"
    assert read_day_totals(rig.path, MON).by_model[MIMO].calls == 1


# ------------------------------------------------------------- what is not stored
@respx.mock
def test_the_spend_row_stored_a_prompt(tmp_path, monkeypatch):
    sentinel = "SENTINEL-PROMPT-7f3a9c Tesla deliveries beat expectations"
    rig = build_rig(tmp_path, monkeypatch)
    news = '{"direction":"up","conviction":"low","subject":"tesla"}'
    respx.post(CHAT_URL).mock(return_value=httpx.Response(
        200, json=chat_reply_body(content=news)))
    reply = _send(rig, chat_request(user=f"- {sentinel}"))
    assert reply.status is ReplyStatus.OK
    rig.ledger.close()
    blobs = b"".join(p.read_bytes() for p in rig.path.parent.glob("llm.sqlite3*"))
    assert sentinel.encode() not in blobs and b"SENTINEL" not in blobs
    assert news.encode() not in blobs, "the reply is a hash and a length, never text"
    row = rig.rows()[0]
    assert len(row["prompt_sha256"]) == 64 and row["prompt_chars"] > len(sentinel)
    assert len(row["reply_sha256"]) == 64 and row["reply_chars"] == len(news)
    with sqlite3.connect(rig.path) as conn:
        text_columns = {r[1] for r in conn.execute("PRAGMA table_info(llm_call)")
                        if r[2] == "TEXT"}
    assert text_columns == {
        "call_key", "market_date", "model_id", "route", "use", "prompt_version",
        "requested_at_utc", "state", "finish_reason", "outcome", "refusal", "served_model",
        "served_provider", "reasoning", "prompt_sha256", "reply_sha256"}


def test_a_dashboard_read_created_a_quota_row(tmp_path):
    from tbot.llm.quota import ProviderQuota, QuotaLedger

    path = tmp_path / "q.sqlite3"
    ledger = QuotaLedger(path, quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    watcher = sqlite3.connect(path)
    before = (watcher.execute("SELECT COUNT(*) FROM quota").fetchone()[0],
              watcher.execute("PRAGMA data_version").fetchone()[0])
    now = dt.datetime(2026, 10, 3, 15, 0, tzinfo=dt.UTC)       # a Saturday
    assert ledger.usage("openrouter", now) == (0, 0, 0.0)
    assert ledger.available("openrouter", now) == (True, "")
    assert ledger.reset_at("openrouter", now) is None
    assert ledger.spend_today(now) == 0.0
    after = (watcher.execute("SELECT COUNT(*) FROM quota").fetchone()[0],
             watcher.execute("PRAGMA data_version").fetchone()[0])
    assert after == before == (0, before[1]), "a read wrote a row"
    ledger.record("openrouter", now)
    assert watcher.execute("SELECT requests FROM quota").fetchone() == (1,), \
        "the write path still creates the row"
    ledger.close()
    watcher.close()

    # The model layer's reader: a missing file is None and creates nothing.
    missing = tmp_path / "never-written.sqlite3"
    assert read_day_totals(missing, MON) is None and not missing.exists()
    empty = tmp_path / "empty.sqlite3"
    open_llm_db(empty).close()
    probe = sqlite3.connect(empty)
    version = probe.execute("PRAGMA data_version").fetchone()[0]
    totals = read_day_totals(empty, MON)
    assert totals is not None and totals.by_model == {} and totals.plan is None
    assert probe.execute("PRAGMA data_version").fetchone()[0] == version
    assert probe.execute("SELECT COUNT(*) FROM llm_call").fetchone()[0] == 0
    probe.close()


def test_a_quota_ledger_read_a_naive_timestamp_as_local_time(tmp_path):
    from tbot.llm.quota import ProviderQuota, QuotaLedger

    ledger = QuotaLedger(tmp_path / "q.sqlite3",
                         quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    naive = dt.datetime(2026, 10, 3, 15, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.usage("openrouter", naive)
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.record("openrouter", naive)
    assert ledger.provider_window_day(dt.datetime(2026, 10, 3, 23, 30, tzinfo=dt.UTC)) == \
        "2026-10-03"
    ledger.close()


def test_the_prompt_token_estimate_ran_thirty_percent_low():
    low = [(100, 140)] * 29
    assert estimate_ratio(low).ratio is None and estimate_ratio(low).warn is None
    assert estimate_ratio([(100, 140)] * 5).warn is None, "five calls are not a finding"
    at_thirty = estimate_ratio([(100, 140)] * 30)
    assert at_thirty.n == 30 and at_thirty.ratio == pytest.approx(1.4) and at_thirty.warn is True
    assert estimate_ratio([(100, 125)] * 30).warn is False
    assert estimate_ratio([(100, 130)] * 30).warn is False, "1.3 itself is not above 1.3"


def test_a_model_worker_wrote_with_the_main_threads_connection(tmp_path):
    ledger = SpendLedger(tmp_path / "llm.sqlite3")
    out: dict = {}

    def worker() -> None:
        out["reserve"] = ledger.reserve(
            _reservation("w1", at=et(10, 0).astimezone(dt.UTC)), _limits())
        out["release"] = ledger.release("w1", "NOT_SENT")
        ledger.record_refusal(call_key="w2", market_date="2026-10-05", model_id=MIMO,
                              route="chat", use="NEWS", prompt_version="v1", attempt=1,
                              reason="NOT_RTH", at=et(10, 0))

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
    assert out["reserve"].ok and out["release"] is True
    assert {r["call_key"]: r["state"] for r in read_rows(tmp_path / "llm.sqlite3")} == \
        {"w1": "RELEASED", "w2": "REFUSED"}
    conn = open_llm_db(tmp_path / "other.sqlite3")
    seen: list = []
    t = threading.Thread(target=lambda: seen.append(conn.execute("SELECT 1").fetchone()))
    t.start()
    t.join()
    assert seen == [(1,)], "the connection is usable from any thread"


# --------------------------------------------------------------- a bad ledger file
def test_a_corrupt_model_ledger_stopped_the_boot(tmp_path):
    from tbot.llm.quota import ProviderQuota, QuotaLedger

    garbage = tmp_path / "garbage.sqlite3"
    garbage.write_bytes(b"this is not a database " * 300)
    ledger = SpendLedger(garbage)          # does not raise
    assert ledger.unavailable_reason
    result = ledger.reserve(_reservation("g1", at=et(10, 0).astimezone(dt.UTC)), _limits())
    assert (result.ok, result.refusal) == (False, "LEDGER_UNAVAILABLE")
    with pytest.raises(LlmDbError):
        ledger.read_plan(MON)            # unreadable is not "no plan"
    assert ledger.active_states("2026-10-05", et(10, 0)) is None

    quota = tmp_path / "q-garbage.sqlite3"
    quota.write_bytes(b"also not a database " * 300)
    old = QuotaLedger(quota, quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    now = dt.datetime(2026, 10, 5, 15, 0, tzinfo=dt.UTC)
    ok, why = old.available("openrouter", now)
    assert ok is False and "ledger unreadable" in why
    old.record("openrouter", now)                           # a no-op, not a raise
    assert old.spend_today(now) is None, "unknown is not zero"
    assert old.usage("openrouter", now) is None

    unavailable = SpendLedger.unavailable("by request")
    assert unavailable.reserve(_reservation("u", at=et(10, 0).astimezone(dt.UTC)),
                               _limits()).refusal == "LEDGER_UNAVAILABLE"


def test_a_ledger_recreated_mid_session_refilled_the_budget(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    for i in range(8):
        assert rig.gate.admit(egress_request(use=Use.DRIVE, call_key=f"d{i}")).ok
    # Someone deletes the file and a new, empty one appears under the same name.
    rig.path.rename(tmp_path / "llm.old")
    for suffix in ("-wal", "-shm"):
        side = tmp_path / f"llm.sqlite3{suffix}"
        if side.exists():
            side.unlink()
    open_llm_db(rig.path).close()
    admission = rig.gate.admit(egress_request(use=Use.DRIVE, call_key="d-new"))
    assert (admission.ok, admission.refusal) == (False, Refusal.LEDGER_UNAVAILABLE)
    assert read_rows(rig.path) == [], "nothing was written to the stranger's file"

    # It stays refused for the rest of the market date ...
    rig.clock.set(et(11, 0))
    assert rig.gate.admit(egress_request(use=Use.DRIVE, call_key="d-later")).refusal is \
        Refusal.LEDGER_UNAVAILABLE
    # ... and on the next one the new file is opened, with no plan in it: the layer
    # is shut until a plan is written, never silently refilled.
    rig.clock.set(et(10, 0, day=dt.date(2026, 10, 6)))
    assert rig.gate.admit(egress_request(use=Use.DRIVE, call_key="d-next")).refusal is \
        Refusal.NO_PLAN


# ----------------------------------------------------------------- end to end
@respx.mock
def test_the_model_spend_table_has_a_writer_in_the_send_path(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    during: list = []

    def reply(request):
        during.extend(rig.rows())
        return httpx.Response(200, json=chat_reply_body())

    respx.post(CHAT_URL).mock(side_effect=reply)
    out = _send(rig, chat_request(call_key="e2e-1"))
    assert out.status is ReplyStatus.OK
    assert [r["state"] for r in during] == ["RESERVED"]
    row = rig.rows()[0]
    assert (row["state"], row["http_status"], row["finish_reason"]) == ("SETTLED", 200, "stop")
    assert row["served_model"] == MIMO and row["served_provider"] == "Xiaomi"
    assert (row["prompt_tokens"], row["completion_tokens"], row["reasoning_tokens"]) == (58, 7, 0)
    assert row["settled_micro_usd"] == 32 and row["reported_micro_usd"] == 31
    assert row["reserved_micro_usd"] == 282 and row["reserved_tokens"] == 624
    assert row["max_tokens"] == 24 and row["temperature"] == 0.0 and row["reasoning"] == "off"
    assert row["est_prompt_tokens"] > 0 and row["latency_ms"] is not None
    totals = read_day_totals(rig.path, MON)
    assert totals.by_model[MIMO].usd_micro == 32 and totals.by_model[MIMO].tokens == 65


def test_a_canary_was_asked_a_third_time(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(9, 31))
    first = rig.gate.admit(egress_request(use=Use.CANARY, call_key="canary#1"))
    assert first.ok
    again = rig.gate.admit(egress_request(use=Use.CANARY, call_key="canary#1"))
    assert again.refusal is Refusal.ALREADY_ASKED, "the same key is never sent twice"
    second = rig.gate.admit(egress_request(use=Use.CANARY, call_key="canary#2", attempt=2))
    assert second.ok
    third = rig.gate.admit(egress_request(use=Use.CANARY, call_key="canary#3", attempt=3))
    assert third.refusal is Refusal.ATTEMPTS_EXHAUSTED
    assert len(rig.rows("state='RESERVED'")) == 2


@respx.mock
def test_a_reservation_released_by_a_send_time_refusal_stayed_reserved(tmp_path, monkeypatch):
    # (a) the send-time re-check refuses
    rig = build_rig(tmp_path, monkeypatch, now=et(15, 29, 58))
    seen_rows: list = []

    class Late:
        def __init__(self, gate):
            self._gate = gate

        def admit(self, req):
            admission = self._gate.admit(req)
            seen_rows.extend(rig.rows())
            rig.clock.set(et(15, 31))
            return admission

        def __getattr__(self, name):
            return getattr(self._gate, name)

    respx.post(CHAT_URL).mock(return_value=httpx.Response(200, json=chat_reply_body()))
    client = OpenRouterClient("k", Late(rig.gate), timeout_s=5.0)
    try:
        client.send(chat_request(call_key="a-1"))
    finally:
        client.close()
    assert [r["state"] for r in seen_rows] == ["RESERVED"]
    assert rig.rows("call_key='a-1'")[0]["state"] == "RELEASED"
    assert read_day_totals(rig.path, MON).by_model[MIMO].usd_micro == 0, \
        "the day's total fell back"

    # (b) the pool is full of abandoned requests and the call never starts
    rig2 = build_rig(tmp_path / "b", monkeypatch, now=et(10, 0))
    hold = threading.Event()

    def block(request):
        hold.wait(10.0)
        return httpx.Response(200, json=chat_reply_body())

    respx.post(CHAT_URL).mock(side_effect=block)
    client2 = _client(rig2, timeout_s=0.3)
    try:
        starters = [threading.Thread(target=client2.send, args=(chat_request(call_key=f"p{i}"),))
                    for i in range(4)]
        for t in starters:
            t.start()
        for t in starters:
            t.join()
        queued = client2.send(chat_request(call_key="queued"))
        assert queued.status is ReplyStatus.TRANSPORT and "saturated" in queued.detail
        assert rig2.rows("call_key='queued'")[0]["state"] == "RELEASED"
        assert {r["state"] for r in rig2.rows("call_key LIKE 'p%'")} == {"RESERVED"}
    finally:
        hold.set()
        client2.close()

    # (c) the client is closed and the request cannot even be queued
    rig3 = build_rig(tmp_path / "c", monkeypatch, now=et(10, 0))
    client3 = _client(rig3)
    client3.close()
    client3.send(chat_request(call_key="closed-1"))
    assert rig3.rows("call_key='closed-1'")[0]["state"] == "RELEASED"


def test_a_burst_of_stories_after_ten_thirty_exhausted_the_news_cap(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(10, 35))
    for i in range(6):
        assert rig.gate.admit(egress_request(call_key=f"s{i}")).ok, i
    seventh = rig.gate.admit(egress_request(call_key="s6"))
    assert seventh.refusal is Refusal.HOURLY_CAP, "the 7th story in 60 minutes"

    # An hour later the rolling window has emptied; unused hours do not carry over.
    rig.clock.set(et(11, 36))
    for i in range(7, 13):
        assert rig.gate.admit(egress_request(call_key=f"s{i}")).ok, i
    assert rig.gate.admit(egress_request(call_key="s13")).refusal is Refusal.HOURLY_CAP
    assert len(rig.rows("state='RESERVED'")) == 12

    # The opening burst: a quarter of the news cap in the first 30 minutes.
    burst = build_rig(tmp_path / "burst", monkeypatch, now=et(9, 31), llm_news_per_hour_cap=20)
    for i in range(6):
        assert burst.gate.admit(egress_request(call_key=f"b{i}")).ok, i
    assert burst.gate.admit(egress_request(call_key="b6")).refusal is Refusal.HOURLY_CAP
    burst.clock.set(et(10, 1))          # the first half hour is over: the hourly cap of 20 rules
    assert burst.gate.admit(egress_request(call_key="b7")).ok


def test_the_dashboard_poll_blocked_the_gates_reservation(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    with sqlite3.connect(rig.path) as probe:
        assert probe.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    reader = sqlite3.connect(rig.path, isolation_level=None)
    reader.execute("BEGIN")
    reader.execute("SELECT COUNT(*) FROM llm_call").fetchall()      # a read transaction, held open
    try:
        admission = rig.gate.admit(egress_request(call_key="polled"))
    finally:
        reader.execute("ROLLBACK")
        reader.close()
    # In a rollback-journal file the open read would block the commit until the
    # 200 ms busy timeout ran out and the answer would be LEDGER_BUSY. Asserted on the
    # answer, not on a stopwatch: this suite is paused and resumed under load.
    assert admission.ok, admission


def test_one_models_spend_was_counted_against_the_others_call_cap(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    rig.set_settings(llm_day_ceiling_calls=3)
    for i in range(3):
        assert rig.gate.admit(egress_request(model_id=MIMO, call_key=f"m{i}")).ok
    assert rig.gate.admit(egress_request(model_id=MIMO, call_key="m3")).refusal is \
        Refusal.DAY_CALLS
    # Jev has its own three calls: calls and tokens are per model.
    for i in range(3):
        assert rig.gate.admit(egress_request(model_id=JEV, call_key=f"j{i}")).ok, i

    # Dollars are combined: 330 micro-dollars holds one MiMo news call (282) and one
    # Jev call (42); a second Jev call (42) would be 366 although Jev alone is 84.
    rig2 = build_rig(tmp_path / "usd", monkeypatch)
    rig2.set_settings(llm_day_ceiling_usd=0.00033)
    assert rig2.gate.admit(egress_request(model_id=MIMO, call_key="m")).ok
    assert rig2.gate.admit(egress_request(model_id=JEV, call_key="j1")).ok
    assert rig2.gate.admit(egress_request(model_id=JEV, call_key="j2")).refusal is \
        Refusal.DAY_USD


def test_the_decision_models_dollar_estimate_used_the_chat_models_price(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    assert rig.gate.admit(egress_request(model_id=MIMO, use=Use.NEWS, call_key="m-n")).ok
    assert rig.gate.admit(egress_request(model_id=JEV, use=Use.NEWS, call_key="j-n")).ok
    assert rig.gate.admit(egress_request(model_id=MIMO, use=Use.DRIVE, call_key="m-d")).ok
    assert rig.gate.admit(egress_request(model_id=JEV, use=Use.DRIVE, call_key="j-d")).ok
    reserved = {r["call_key"]: (r["reserved_micro_usd"], r["rate_in_micro"], r["rate_out_micro"])
                for r in rig.rows()}
    assert reserved == {
        "m-n": (282, 435_000, 870_000), "j-n": (42, 42_000, 0),
        "m-d": (369, 435_000, 870_000), "j-d": (51, 42_000, 0)}


def test_the_model_ledger_is_created_private_and_refuses_a_non_wal_file(tmp_path, monkeypatch):
    path = tmp_path / "fresh" / "llm.sqlite3"
    old_umask = os.umask(0)
    try:
        open_llm_db(path).close()
    finally:
        os.umask(old_umask)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    loose = tmp_path / "loose.sqlite3"
    loose.write_bytes(b"")
    loose.chmod(0o644)
    open_llm_db(loose).close()
    assert stat.S_IMODE(loose.stat().st_mode) == 0o600, "an older, looser file is tightened"

    class NotWal:
        def execute(self, sql, *args):
            row = ("delete",) if "journal_mode" in sql else None
            return types.SimpleNamespace(fetchone=lambda: row)

        def close(self):
            pass

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: NotWal())
    with pytest.raises(LlmDbError, match="not wal"):
        open_llm_db(tmp_path / "other.sqlite3")
    assert SpendLedger(tmp_path / "third.sqlite3").unavailable_reason, \
        "the ledger refuses everything rather than run without WAL"


def test_model_ledger_reads_use_a_uri_that_survives_a_hash_in_the_path(tmp_path):
    odd = tmp_path / "dir with # and ? in it"
    odd.mkdir()
    path = odd / "llm.sqlite3"
    open_llm_db(path).close()
    totals = read_day_totals(path, MON)
    assert totals is not None and totals.by_model == {}


def test_day_tokens_is_per_model_and_does_not_block_the_other_model(tmp_path, monkeypatch):
    """DAY_TOKENS is summed per (market_date, model_id): MiMo reaching its ceiling does
    not stop Jev, which is admitted until its own tokens reach the same ceiling."""
    rig = build_rig(tmp_path, monkeypatch, now=et(9, 40))
    # Tightening config after the plan row was written applies at the next call.
    rig.box[0] = settings(llm_day_ceiling_tokens=1500)
    # MiMo news reserves 600 + 24 = 624 tokens; Jev news reserves 1000 + 256 = 1256.
    assert rig.gate.admit(egress_request(model_id=MIMO, call_key="m1")).ok
    assert rig.gate.admit(egress_request(model_id=MIMO, call_key="m2")).ok
    third = rig.gate.admit(egress_request(model_id=MIMO, call_key="m3"))
    assert third.refusal is Refusal.DAY_TOKENS, third
    assert rig.gate.admit(egress_request(model_id=JEV, call_key="j1")).ok, \
        "Jev was refused for MiMo's tokens"
    second_jev = rig.gate.admit(egress_request(model_id=JEV, call_key="j2"))
    assert second_jev.refusal is Refusal.DAY_TOKENS, second_jev


def test_month_usd_and_twenty_one_session_window(tmp_path, monkeypatch):
    """MONTH_USD sums the last 21 sessions (today and 20 back), stepped by the exchange
    calendar: a row 20 sessions back counts, one 21 back does not, Labor Day is no session."""
    rig = build_rig(tmp_path, monkeypatch, llm_month_ceiling_usd=1.0, now=et(9, 40))
    sessions = hours.last_sessions(rig.day, 22)
    assert dt.date(2026, 9, 7) not in sessions, "a holiday is not a session"
    twenty_back, twenty_one_back = sessions[20], sessions[21]

    def book(key: str, day: dt.date, micro: int) -> None:
        with rig.ledger.locked() as conn:
            conn.execute(
                "INSERT INTO llm_call (call_key, market_date, model_id, route, use, "
                "prompt_version, attempt, requested_at_utc, state, reserved_micro_usd, "
                "reserved_tokens, settled_micro_usd) "
                "VALUES (?,?,?,'chat','NEWS','v1',1,?,'SETTLED',?,100,?)",
                (key, day.isoformat(), MIMO, f"{day.isoformat()}T14:00:00.000000Z", micro, micro))

    book("outside", twenty_one_back, 999_900)
    assert rig.gate.admit(egress_request(call_key="m-a")).ok, \
        "a row 21 sessions back was counted in the month"
    book("inside", twenty_back, 999_900)
    refused = rig.gate.admit(egress_request(call_key="m-b"))
    assert refused.refusal is Refusal.MONTH_USD, refused


def test_min_plan_row_and_config_for_ceilings_and_first30_cap(tmp_path, monkeypatch):
    """Gate enforces min(plan row, config now) for ceilings, and enforces first-30-minute cap."""
    rig = build_rig(tmp_path, monkeypatch, now=et(9, 31))
    rig.box[0] = settings(llm_day_ceiling_calls=2)

    assert rig.gate.admit(egress_request(call_key="c1")).ok is True
    assert rig.gate.admit(egress_request(call_key="c2")).ok is True
    c3 = rig.gate.admit(egress_request(call_key="c3"))
    assert c3.ok is False and c3.refusal is Refusal.DAY_CALLS

    rig2 = build_rig(tmp_path / "r2", monkeypatch, llm_news_per_hour_cap=12, now=et(9, 31))
    for i in range(6):
        assert rig2.gate.admit(egress_request(use=Use.NEWS, call_key=f"news-30-{i}")).ok is True
    news_7 = rig2.gate.admit(egress_request(use=Use.NEWS, call_key="news-30-6"))
    assert news_7.ok is False and news_7.refusal is Refusal.HOURLY_CAP
    assert "first 30 minutes" in news_7.detail


def test_news_rolling_window_is_strictly_sixty_minutes(tmp_path, monkeypatch):
    """The rolling window for news_per_hour_cap is strictly 60 minutes: a call 61m ago
    has rolled off, but a call 59m ago still counts."""
    rig = build_rig(tmp_path, monkeypatch, llm_news_per_hour_cap=2, now=et(11, 0))

    t_61m = et(9, 59)
    t_55m = et(10, 5)
    with rig.ledger.locked() as conn:
        conn.execute(
            "INSERT INTO llm_call (call_key, market_date, model_id, route, use, requested_at_utc, state, "
            "reserved_micro_usd, reported_micro_usd, reserved_tokens, prompt_version, attempt) "
            "VALUES ('n-old', ?, ?, 'chat', 'NEWS', ?, 'SETTLED', 200, 200, 100, 'v1', 1)",
            (rig.day.isoformat(), MIMO, hours.iso_utc(t_61m))
        )
        conn.execute(
            "INSERT INTO llm_call (call_key, market_date, model_id, route, use, requested_at_utc, state, "
            "reserved_micro_usd, reported_micro_usd, reserved_tokens, prompt_version, attempt) "
            "VALUES ('n-mid', ?, ?, 'chat', 'NEWS', ?, 'SETTLED', 200, 200, 100, 'v1', 1)",
            (rig.day.isoformat(), MIMO, hours.iso_utc(t_55m))
        )

    assert rig.gate.admit(egress_request(use=Use.NEWS, call_key="n-now-1")).ok is True
    res = rig.gate.admit(egress_request(use=Use.NEWS, call_key="n-now-2"))
    assert res.ok is False and res.refusal is Refusal.HOURLY_CAP
    assert "last 60 minutes" in res.detail

