"""Shared builders for the model gate's tests (build group L1 LLM-GATE).

Nothing here talks to a network or reads a credential. A test that wants the REAL
gate builds a :class:`Rig`: a real ``LiveGate`` over a real ``SpendLedger`` on a
temporary file, with the wall clock replaced by a settable fake and a plan row
written before the open, exactly as the sidecar will write it. Tests then change
the clock, the configuration or the pauses and watch what the gate does.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from tbot.config import load_config
from tbot.llm import hours
from tbot.llm.breaker import HostBreaker
from tbot.llm.budget import USE_SPECS, LlmSettings, compute_plan
from tbot.llm.client import ChatRequest
from tbot.llm.gate import EgressRequest, LiveGate
from tbot.llm.hours import Use
from tbot.llm.pinned import ENDPOINTS, PINNED, Route
from tbot.llm.spend import SpendLedger
from tbot.market_calendar import ET, session_for

MON = dt.date(2026, 10, 5)      # a Monday; 09:30 ET is 13:30Z (EDT)
MIMO = "xiaomi/mimo-v2.6-pro"
JEV = "typesafe/jev-1.13-20260917"
CHAT_URL = ENDPOINTS[Route.CHAT]
DECISION_URL = ENDPOINTS[Route.DECISION]
NEWS_JSON = '{"direction":"up","conviction":"high","subject":"tesla"}'


def et(hh: int, mm: int, ss: int = 0, day: dt.date = MON, micro: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hh, mm, ss, micro, tzinfo=ET)


def config(**over) -> dict:
    return {**load_config(env={}), **over}


def settings(**over) -> LlmSettings:
    return LlmSettings.from_config(config(**over))


class Clock:
    """A settable stand-in for ``hours.wall_now``."""

    def __init__(self, now: dt.datetime) -> None:
        self.now = now

    def __call__(self) -> dt.datetime:
        return self.now

    def set(self, ts: dt.datetime) -> None:
        self.now = ts


@dataclass
class Rig:
    path: Path
    ledger: SpendLedger
    breaker: HostBreaker
    gate: LiveGate
    clock: Clock
    kill_file: Path
    box: list
    owner: dict = field(default_factory=lambda: {"ok": True})
    day: dt.date = MON

    def set_settings(self, **over) -> LlmSettings:
        self.box[0] = settings(**over)
        return self.box[0]

    def rows(self, where: str = "", params: tuple = ()) -> list[dict]:
        return read_rows(self.path, where, params)

    def states(self) -> dict[str, str]:
        with sqlite3.connect(self.path) as conn:
            return {f"{r[0]}/{r[1]}/{r[2]}": r[3] for r in conn.execute(
                "SELECT scope, scope_key, state, reason FROM llm_gate_state")}


def read_rows(path: Path, where: str = "", params: tuple = ()) -> list[dict]:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        sql = "SELECT * FROM llm_call" + (f" WHERE {where}" if where else "")
        return [dict(r) for r in conn.execute(sql + " ORDER BY requested_at_utc, call_key",
                                              params)]
    finally:
        conn.close()


def build_rig(tmp_path: Path, monkeypatch, *, now: dt.datetime | None = None,
              day: dt.date = MON, plan: bool = True,
              plan_written: dt.datetime | None = None, owner: bool = True,
              **cfg) -> Rig:
    """A real gate over a real ledger. The clock starts at 10:00 ET on ``day``."""
    clock = Clock(now or et(10, 0, day=day))
    monkeypatch.setattr(hours, "wall_now", clock)
    path = tmp_path / "llm.sqlite3"
    ledger = SpendLedger(path)
    breaker = HostBreaker()
    box = [settings(**cfg)]
    rig_owner = {"ok": owner}
    kill = tmp_path / "llm.off"
    gate = LiveGate(lambda: box[0], ledger, breaker, ledger.read_plan,
                    lambda: rig_owner["ok"], kill)
    rig = Rig(path, ledger, breaker, gate, clock, kill, box, rig_owner, day)
    if plan:
        write_day_plan(rig, written=plan_written or et(8, 45, day=day))
    return rig


def write_day_plan(rig: Rig, *, written: dt.datetime | None = None,
                   sessions_used: int = 0) -> bool:
    session = session_for(rig.day)
    plan = compute_plan(session, rig.box[0], sessions_used, market_date=rig.day)
    stamp = written or et(8, 45, day=rig.day)
    return rig.ledger.write_plan(plan, now=stamp, clock=lambda: stamp)


def chat_body(model_id: str = MIMO, out: int = 24, **over) -> dict:
    body = {
        "model": model_id,
        "messages": [{"role": "system", "content": "rules"},
                     {"role": "user", "content": "data"}],
        "max_tokens": out, "stream": False, "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "reasoning": {"enabled": False},
        "provider": {"data_collection": "deny"},
    }
    body.update(over)
    return body


def decision_body(model_id: str = JEV, **over) -> dict:
    req_model = PINNED[model_id].request_model_id if model_id in PINNED else model_id
    body = {"model": req_model, "state": "TSLA: deliveries beat",
            "questions": {"direction": {"type": "choice", "instructions": "which way",
                                        "criteria": {"up": "rises", "down": "falls"}}}}
    body.update(over)
    return body


def egress_request(*, model_id: str = MIMO, use: Use = Use.NEWS, call_key: str = "k1",
                   est: int | None = None, out: int | None = None,
                   **over) -> EgressRequest:
    """A request the real gate would admit at 10:00 ET, with fields to break.

    ``est`` defaults to half the use's input cap, so it is inside the cap for every
    use and every route."""
    pin = PINNED[model_id]
    cap = USE_SPECS[use].out_cap(pin.route) if out is None else out
    if est is None:
        est = USE_SPECS[use].in_cap(pin.route) // 2
    body = (chat_body(model_id, cap) if pin.route is Route.CHAT else decision_body(model_id))
    base = EgressRequest(
        route=pin.route, model_id=model_id, use=use, call_key=call_key, body=body,
        est_prompt_tokens=est, max_out_tokens=cap, prompt_sha256="a" * 64, prompt_chars=300,
        prompt_version="v1", attempt=1, free=False,
        rate_in_micro=pin.rate_in_micro_per_mtok, rate_out_micro=pin.rate_out_micro_per_mtok,
        reasoning=pin.reasoning, temperature=0.0 if pin.route is Route.CHAT else None)
    return dataclasses.replace(base, **over) if over else base


def chat_request(*, call_key: str = "k1", use: Use = Use.NEWS, model: str = MIMO,
                 user: str = "- Tesla deliveries beat expectations", out: int | None = None,
                 **over) -> ChatRequest:
    pin = PINNED[model]
    return ChatRequest(
        model=pin, use=use, call_key=call_key, system="Answer with one JSON object.",
        user=user, max_out_tokens=USE_SPECS[use].out_cap(Route.CHAT) if out is None else out,
        prompt_version="v1", **over)


def chat_reply_body(content: str = NEWS_JSON, *, finish: str | None = "stop",
                    served: str | None = MIMO, provider: str | None = "Xiaomi",
                    usage: dict | None = None, tool_calls: list | None = None) -> dict:
    message: dict = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    choice: dict = {"message": message}
    if finish is not None:
        choice["finish_reason"] = finish
    body: dict = {"choices": [choice],
                  "usage": usage if usage is not None else
                  {"prompt_tokens": 58, "completion_tokens": 7, "cost": 0.000031,
                   "completion_tokens_details": {"reasoning_tokens": 0}}}
    if served is not None:
        body["model"] = served
    if provider is not None:
        body["provider"] = provider
    return body


def decision_reply_body(*, served: str | None = JEV, direction: str = "up",
                        probabilities: object = None, confidence: object = 0.94,
                        noul: object = 0.97, usage: dict | None = None,
                        answers: dict | None = None) -> dict:
    if answers is None:
        answers = {
            "direction": {"type": "choice", "choice": direction,
                          "probabilities": ({"unclear": 0.04, "down": 0.0, "up": 0.96}
                                            if probabilities is None else probabilities),
                          "confidence": confidence},
        }
    body: dict = {"id": "gen-1", "provider": "TypeSafe", "answers": answers,
                  "usage": usage if usage is not None else
                  {"input_tokens": 360, "output_tokens": 58, "cost": 0.00001512}}
    if served is not None:
        body["model"] = served
    return body


def json_text(body: object) -> str:
    return json.dumps(body)
