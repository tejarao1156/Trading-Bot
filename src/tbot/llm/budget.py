"""The day's model budget, worked out in advance by code and held on disk.

The operator's second constraint is that the cost is analysed and a budget held
BEFORE trading starts. This module is that analysis, and it is pure arithmetic:

* It imports **neither the client, the egress, the decision client nor the router,
  and not ``httpx``** (a test reads the source). A model deciding whether the day's
  model use is affordable would be circular, and the plan is written at 08:30 ET,
  when the gate is closed by design, so it could not call one even by mistake.
* It holds the **worst case at the caps**, never a forecast. A forecast from fewer
  than thirty sessions is not a finding (CLAUDE.md section 5), and a forecast of
  zero stories would hold a budget of zero and leave the 11:00 story unreadable.
  ``INSUFFICIENT (n=k of 30 sessions)`` is printed until thirty sessions of model
  use exist, and **the caps never adapt to it**.
* Every number is an integer: micro-dollars and tokens. The per-call reservation
  of a pinned model at a use's caps is whole micro-dollars rounded up.

**The row is write-once** (``INSERT OR IGNORE`` on the market date). A later,
higher configuration cannot raise it; the gate uses ``min(plan row, config now)``,
so tightening applies at the next call and loosening from the next market date.

Writer: the sidecar's first loop pass at or after :data:`PLAN_EARLIEST_ET` on a
session day and strictly before the open. Readers: the gate on every call, the
panel and the status script. Restart: the row is on disk and is never rewritten.
It has no venue: it is an operating cost, and its rows carry a model id.

**Output tokens are the lever for MiMo and input tokens the lever for Jev.** MiMo's
output costs twice its input and Jev's output is free, so each use carries a hard
output cap (news 24, drive 24, canary 16 for chat), the reservation uses the cap
and never an estimate of the reply, and the reply is one small JSON object with no
sentence in it.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from types import MappingProxyType

from tbot.llm import hours
from tbot.llm.hours import MIN_WINDOW_END_MARGIN_MIN, REGULAR_SESSION_MINUTES, Use
from tbot.llm.pinned import PINNED, Route
from tbot.market_calendar import ET, Session

__all__ = [
    "INSUFFICIENT_FLOOR",
    "MODEL_SWITCHES",
    "PLAN_EARLIEST_ET",
    "PLAN_VERSION",
    "USE_SPECS",
    "LlmSettings",
    "Plan",
    "UseSpec",
    "compute_plan",
    "model_enabled",
    "plan_line",
    "read_plan",
    "write_plan",
]

log = logging.getLogger(__name__)

PLAN_VERSION = 1
PLAN_EARLIEST_ET = dt.time(3, 55)
"""The sidecar writes the day's row on its first pass at or after this time (after
the 06:00 boot and the calendar read) and strictly before the open. 03:55, not
09:00, so a check at 03:55 can see today's row."""

INSUFFICIENT_FLOOR = 30
"""Sessions of model use before a recorded rate is a finding."""

_SCALE_STEPS = 1000
"""Resolution of the common cap factor when a plan must be scaled down."""


@dataclass(frozen=True, slots=True)
class UseSpec:
    """Token caps for one use, per route. Constants: no tokenizer is available
    offline, so these are estimates, and the gate refuses a prompt estimated over
    ``in_cap``. Chat outputs are the operator's binding output caps."""

    use: Use
    chat_in: int
    chat_out: int
    decision_in: int
    decision_out: int
    max_attempts: int
    """Attempts per subject: the canary is asked once and retried once (09:35); a
    news story may be re-asked once on a changed headline set; a drive fire is asked
    once. A third attempt is ``ATTEMPTS_EXHAUSTED``."""

    def in_cap(self, route: Route) -> int:
        return self.chat_in if route is Route.CHAT else self.decision_in

    def out_cap(self, route: Route) -> int:
        return self.chat_out if route is Route.CHAT else self.decision_out


USE_SPECS: Mapping[Use, UseSpec] = MappingProxyType({
    Use.NEWS: UseSpec(Use.NEWS, 600, 24, 1000, 256, 2),
    Use.DRIVE: UseSpec(Use.DRIVE, 800, 24, 1200, 160, 1),
    Use.CANARY: UseSpec(Use.CANARY, 200, 16, 500, 160, 2),
})

MODEL_SWITCHES: Mapping[str, str] = MappingProxyType({
    "xiaomi/mimo-v2.6-pro": "mimo_enabled",
    "typesafe/jev-1.13-20260917": "jev_enabled",
})
"""Pinned model id -> the :class:`LlmSettings` switch that enables it. Disabling
one leaves the other untouched: one global paid switch once enabled every model."""

DECISION_PATHS = ("v1_systemone", "alpha_decisions")


# ----------------------------------------------------------------- settings
def _problem(key: str, value: object, why: str) -> str:
    return f"{key}={value!r}: {why}"


def _boolean(cfg: Mapping, key: str, problems: list[str]) -> bool:
    value = cfg.get(key)
    if isinstance(value, bool):
        return value
    problems.append(_problem(key, value, "unknown input, not a boolean"))
    return False


def _number(cfg: Mapping, key: str, problems: list[str]) -> float | None:
    """A finite real number, or ``None`` with a problem recorded. ``bool`` is not a
    number here (``True`` would read as 1), and neither is ``"5"``."""
    value = cfg.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        problems.append(_problem(key, value, "unknown input, not a number"))
        return None
    if not math.isfinite(value):
        problems.append(_problem(key, value, "unknown input, not finite"))
        return None
    return value


def _whole(cfg: Mapping, key: str, problems: list[str]) -> int | None:
    value = _number(cfg, key, problems)
    if value is None:
        return None
    if int(value) != value:
        problems.append(_problem(key, value, "unknown input, not a whole number"))
        return None
    return int(value)


def _micro(dollars: float) -> int:
    """Whole micro-dollars from a dollar figure, without a float round-off."""
    try:
        return int((Decimal(repr(dollars)) * 1_000_000).to_integral_value())
    except InvalidOperation:  # pragma: no cover - dollars is finite here
        return 0


@dataclass(frozen=True, slots=True)
class LlmSettings:
    """The model layer's host settings, read once and validated here.

    ``0`` on a budget means OFF ("budget 0"), not "no limit": the truthiness trap
    (``if cap:``) read a zero budget as unlimited elsewhere in this repository. A
    negative is kept as written and refuses everything. NaN, infinity, a string
    or a bool where a number belongs is "unknown input": the layer is OFF with
    the reason, never infinite and never zero-by-accident.
    """

    shadow_enabled: bool
    window_start_et: str
    preopen_enabled: bool
    mimo_enabled: bool
    jev_enabled: bool
    decision_path: str
    day_usd_micro: int
    day_tokens: int
    day_calls: int
    month_usd_micro: int
    cap_news: int
    cap_drive: int
    cap_canary: int
    news_per_hour_cap: int
    window_end_margin_min: float
    call_timeout_s: float
    max_completion_tokens: int
    problems: tuple[str, ...] = ()

    @property
    def off_reason(self) -> str:
        return "; ".join(self.problems)

    @property
    def armed(self) -> bool:
        return not self.problems

    def cap(self, use: Use) -> int:
        return {Use.NEWS: self.cap_news, Use.DRIVE: self.cap_drive,
                Use.CANARY: self.cap_canary}.get(use, 0)

    def out_cap(self, route: Route, use: Use) -> int:
        """The output cap for a call: the use's constant, never above the host's."""
        spec = USE_SPECS[use]
        if route is Route.CHAT:
            return min(spec.chat_out, self.max_completion_tokens)
        return spec.decision_out

    @classmethod
    def from_config(cls, cfg: Mapping) -> LlmSettings:
        """The validator. Never raises; every problem is named in ``problems``."""
        problems: list[str] = []
        shadow = _boolean(cfg, "llm_shadow_enabled", problems)
        preopen = _boolean(cfg, "llm_preopen_enabled", problems)
        start_et = cfg.get("llm_window_start_et")
        if not isinstance(start_et, str):
            problems.append(_problem("llm_window_start_et", start_et, "unknown input, not a string"))
            start_et = "04:00"
        else:
            try:
                dt.datetime.strptime(start_et, "%H:%M")
            except ValueError:
                problems.append(_problem("llm_window_start_et", start_et, "must be HH:MM"))
                start_et = "04:00"
        mimo = _boolean(cfg, "llm_mimo_enabled", problems)
        jev = _boolean(cfg, "llm_jev_enabled", problems)
        path = cfg.get("llm_decision_path")
        if path not in DECISION_PATHS:
            problems.append(_problem("llm_decision_path", path,
                                     f"unknown input, not one of {list(DECISION_PATHS)}"))
            path = "v1_systemone"

        def budget(key: str) -> float:
            value = _number(cfg, key, problems)
            if value is None:
                return 0
            if value == 0:
                problems.append(_problem(key, value, "budget 0"))
            elif value < 0:
                problems.append(_problem(key, value, "a negative ceiling refuses everything"))
            return value

        def count(key: str, *, budget_zero: bool) -> int:
            value = _whole(cfg, key, problems)
            if value is None:
                return 0
            if value == 0 and budget_zero:
                problems.append(_problem(key, value, "budget 0"))
            elif value < 0:
                problems.append(_problem(key, value, "a negative ceiling refuses everything"))
            return value

        day_usd = budget("llm_day_ceiling_usd")
        month_usd = budget("llm_month_ceiling_usd")
        day_tokens = count("llm_day_ceiling_tokens", budget_zero=True)
        day_calls = count("llm_day_ceiling_calls", budget_zero=True)
        cap_news = count("llm_cap_news", budget_zero=False)
        cap_drive = count("llm_cap_drive", budget_zero=False)
        cap_canary = count("llm_cap_canary", budget_zero=False)
        hour_cap = count("llm_news_per_hour_cap", budget_zero=False)

        margin = _number(cfg, "llm_window_end_margin_min", problems)
        if margin is None:
            margin = MIN_WINDOW_END_MARGIN_MIN
        elif margin < MIN_WINDOW_END_MARGIN_MIN or margin > 120.0:
            problems.append(_problem(
                "llm_window_end_margin_min", margin,
                f"out of range {MIN_WINDOW_END_MARGIN_MIN}..120: the window must end "
                "before the flatten"))
        timeout = _number(cfg, "llm_call_timeout_s", problems)
        if timeout is None:
            timeout = 30.0
        elif not 2.0 <= timeout <= 120.0:
            problems.append(_problem("llm_call_timeout_s", timeout, "out of range 2..120"))
        completion = _whole(cfg, "llm_max_completion_tokens", problems)
        if completion is None:
            completion = 16
        elif not 16 <= completion <= 300:
            problems.append(_problem("llm_max_completion_tokens", completion,
                                     "out of range 16..300"))

        return cls(
            shadow_enabled=shadow, window_start_et=start_et, preopen_enabled=preopen,
            mimo_enabled=mimo, jev_enabled=jev,
            decision_path=path, day_usd_micro=_micro(day_usd), day_tokens=day_tokens,
            day_calls=day_calls, month_usd_micro=_micro(month_usd),
            cap_news=cap_news, cap_drive=cap_drive, cap_canary=cap_canary,
            news_per_hour_cap=hour_cap, window_end_margin_min=float(margin),
            call_timeout_s=float(timeout), max_completion_tokens=completion,
            problems=tuple(problems))


def model_enabled(settings: LlmSettings, model_id: str) -> bool:
    switch = MODEL_SWITCHES.get(model_id)
    return bool(switch and getattr(settings, switch, False))


# --------------------------------------------------------------------- plan
@dataclass(frozen=True, slots=True)
class Plan:
    """One market date's held budget."""

    market_date: dt.date | None
    state: str
    """``NO_SESSION``, ``OFF``, ``ARMED`` or ``ARMED_REDUCED``."""
    reason: str
    session_open_utc: dt.datetime | None
    session_close_utc: dt.datetime | None
    window_end_utc: dt.datetime | None
    margin_min: float | None
    minutes: int
    caps: Mapping[str, int]
    news_per_hour_cap: int
    factor: tuple[int, int]
    held_usd_micro: int
    held_tokens: int
    held_calls: int
    held_by_model: Mapping[str, Mapping[str, int]]
    ceilings: Mapping[str, int]
    prices: Mapping[str, tuple[int, int]]
    sessions_with_model_use: int | None = None
    plan_version: int = PLAN_VERSION
    written_at_utc: dt.datetime | None = None

    @property
    def armed(self) -> bool:
        return self.state in ("ARMED", "ARMED_REDUCED")

    def cap_for(self, use: Use) -> int:
        return int(self.caps.get(use.value, 0))


def _per_call_micro(model_id: str, spec: UseSpec, settings: LlmSettings) -> tuple[int, int]:
    """``(reserved micro-dollars, reserved tokens)`` for one call, at the use's caps."""
    pin = PINNED[model_id]
    in_cap = spec.in_cap(pin.route)
    out_cap = settings.out_cap(pin.route, spec.use)
    micro = -(-(in_cap * pin.rate_in_micro_per_mtok
                + out_cap * pin.rate_out_micro_per_mtok) // 1_000_000)
    return micro, in_cap + out_cap


def _caps_at(settings: LlmSettings, factor: Fraction) -> dict[str, int]:
    """News and drive scale by ONE common factor; the canary is exempt, because one
    ask a day proves the key, the id and the parse whatever the session's length."""
    return {
        Use.NEWS.value: math.floor(max(settings.cap_news, 0) * factor),
        Use.DRIVE.value: math.floor(max(settings.cap_drive, 0) * factor),
        Use.CANARY.value: max(settings.cap_canary, 0),
    }


def _held(settings: LlmSettings, models: list[str], caps: Mapping[str, int]
          ) -> tuple[dict[str, dict[str, int]], int]:
    """Worst-case calls, tokens and micro-dollars per model, and the dollar total."""
    by_model: dict[str, dict[str, int]] = {}
    for model_id in models:
        calls = tokens = micro = 0
        for use, spec in USE_SPECS.items():
            n = caps[use.value]
            per_micro, per_tokens = _per_call_micro(model_id, spec, settings)
            calls += n
            tokens += n * per_tokens
            micro += n * per_micro
        by_model[model_id] = {"calls": calls, "tokens": tokens, "usd_micro": micro}
    return by_model, sum(m["usd_micro"] for m in by_model.values())


def compute_plan(session: Session | None, settings: LlmSettings,
                 sessions_with_model_use: int | None = None, *,
                 market_date: dt.date | None = None) -> Plan:
    """The day's plan. Pure: the same inputs always give the same plan.

    ``sessions_with_model_use`` is for display only and **never moves a cap**.
    """
    day = session.date if session is not None else market_date
    ceilings = {"day_usd_micro": settings.day_usd_micro, "day_tokens": settings.day_tokens,
                "day_calls": settings.day_calls, "month_usd_micro": settings.month_usd_micro}
    zero_caps = {u.value: 0 for u in USE_SPECS}
    enabled = [m for m in MODEL_SWITCHES if model_enabled(settings, m)]
    prices = {m: (PINNED[m].rate_in_micro_per_mtok, PINNED[m].rate_out_micro_per_mtok)
              for m in enabled}

    def plan(state: str, reason: str, caps: Mapping[str, int], factor: Fraction,
             by_model: Mapping[str, Mapping[str, int]], total: int) -> Plan:
        close = session.close if session is not None else None
        margin = settings.window_end_margin_min
        return Plan(
            market_date=day, state=state, reason=reason,
            session_open_utc=session.open.astimezone(dt.UTC) if session else None,
            session_close_utc=close.astimezone(dt.UTC) if close else None,
            window_end_utc=((close - dt.timedelta(minutes=margin)).astimezone(dt.UTC)
                            if close else None),
            margin_min=margin if session else None,
            minutes=session.minutes if session else 0, caps=MappingProxyType(dict(caps)),
            news_per_hour_cap=settings.news_per_hour_cap,
            factor=(factor.numerator, factor.denominator),
            held_usd_micro=total,
            held_tokens=max((m["tokens"] for m in by_model.values()), default=0),
            held_calls=max((m["calls"] for m in by_model.values()), default=0),
            held_by_model=MappingProxyType({k: MappingProxyType(dict(v))
                                            for k, v in by_model.items()}),
            ceilings=MappingProxyType(ceilings), prices=MappingProxyType(prices),
            sessions_with_model_use=sessions_with_model_use)

    if session is None:
        return plan("NO_SESSION", "the exchange is shut", zero_caps, Fraction(0), {}, 0)
    if settings.problems:
        return plan("OFF", settings.off_reason, zero_caps, Fraction(0), {}, 0)
    if not enabled:
        return plan("OFF", "no model is enabled", zero_caps, Fraction(0), {}, 0)

    # One common factor for both models, so they keep answering the same subjects.
    # Scaled by the use window, not the whole session: a 13:00 close is
    # (210 - 30) / (390 - 30) = 0.5, and 210/390 would be 0.538.
    margin = Fraction(str(settings.window_end_margin_min))
    window = Fraction(session.minutes) - margin
    full = Fraction(REGULAR_SESSION_MINUTES) - margin
    f0 = max(Fraction(0), min(Fraction(1), window / full))

    def fits(by_model: Mapping[str, Mapping[str, int]], total: int) -> bool:
        return (total <= settings.day_usd_micro
                and all(m["tokens"] <= settings.day_tokens and m["calls"] <= settings.day_calls
                        for m in by_model.values()))

    caps = _caps_at(settings, f0)
    by_model, total = _held(settings, enabled, caps)
    if fits(by_model, total):
        return plan("ARMED", "", caps, f0, by_model, total)
    for step in range(_SCALE_STEPS, -1, -1):
        factor = f0 * Fraction(step, _SCALE_STEPS)
        caps = _caps_at(settings, factor)
        by_model, total = _held(settings, enabled, caps)
        if fits(by_model, total):
            return plan("ARMED_REDUCED",
                        f"the worst case at the configured caps was over a ceiling; "
                        f"news and drive caps scaled by {float(factor):.3f}",
                        caps, factor, by_model, total)
    return plan("OFF", "the ceilings are below the cost of the daily canary alone",
                zero_caps, Fraction(0), {}, 0)


# ---------------------------------------------------------------- the row
def _iso(ts: dt.datetime | None) -> str | None:
    return hours.iso_utc(ts) if ts is not None else None


def _parse_ts(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=dt.UTC)


def write_plan(conn: sqlite3.Connection, plan: Plan, *, now: dt.datetime | None = None,
               clock: Callable[[], dt.datetime] | None = None) -> bool:
    """Write the day's row once. ``False`` if a row for that date already exists.

    ``INSERT OR IGNORE``: a restart, a second pass or a higher configuration
    cannot replace what is already held. The row's ``written_at_utc`` is the wall
    clock at the write, which is what the gate compares with the open.
    """
    if plan.market_date is None:
        raise ValueError("a plan row needs its market date")
    wall = clock() if clock is not None else hours.wall_now()
    if now is not None:
        if abs((now - wall).total_seconds()) > 1.0:
            raise ValueError(
                f"write_plan: stamp {now.isoformat()} differs from the clock ({wall.isoformat()}) "
                f"by more than 1 second"
            )
        stamp = now
    else:
        stamp = wall
    caps_json = json.dumps({
        "caps": dict(plan.caps), "news_per_hour_cap": plan.news_per_hour_cap,
        "factor": list(plan.factor), "minutes": plan.minutes,
        "held_by_model": {k: dict(v) for k, v in plan.held_by_model.items()},
        "sessions_with_model_use": plan.sessions_with_model_use}, sort_keys=True)
    cur = conn.execute(
        "INSERT OR IGNORE INTO llm_budget_day (market_date, state, reason, session_open_utc,"
        " session_close_utc, window_end_utc, margin_min, caps_json, held_usd_micro,"
        " held_tokens, held_calls, ceilings_json, prices_json, plan_version, written_at_utc)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (plan.market_date.isoformat(), plan.state, plan.reason[:300],
         _iso(plan.session_open_utc), _iso(plan.session_close_utc),
         _iso(plan.window_end_utc), plan.margin_min, caps_json, plan.held_usd_micro,
         plan.held_tokens, plan.held_calls, json.dumps(dict(plan.ceilings), sort_keys=True),
         json.dumps({k: list(v) for k, v in plan.prices.items()}, sort_keys=True),
         plan.plan_version, hours.iso_utc(stamp)))
    return cur.rowcount == 1


def read_plan(conn: sqlite3.Connection, market_date: dt.date) -> Plan | None:
    """The row for ``market_date``, or ``None`` if there is none. Never writes."""
    row = conn.execute(
        "SELECT state, reason, session_open_utc, session_close_utc, window_end_utc,"
        " margin_min, caps_json, held_usd_micro, held_tokens, held_calls, ceilings_json,"
        " prices_json, plan_version, written_at_utc FROM llm_budget_day WHERE market_date=?",
        (market_date.isoformat(),)).fetchone()
    if row is None:
        return None
    extra = json.loads(row[6])
    factor = extra.get("factor") or [0, 1]
    return Plan(
        market_date=market_date, state=row[0], reason=row[1],
        session_open_utc=_parse_ts(row[2]), session_close_utc=_parse_ts(row[3]),
        window_end_utc=_parse_ts(row[4]), margin_min=row[5],
        minutes=int(extra.get("minutes", 0)),
        caps=MappingProxyType({k: int(v) for k, v in (extra.get("caps") or {}).items()}),
        news_per_hour_cap=int(extra.get("news_per_hour_cap", 0)),
        factor=(int(factor[0]), int(factor[1])),
        held_usd_micro=row[7], held_tokens=row[8], held_calls=row[9],
        held_by_model=MappingProxyType({
            k: MappingProxyType({a: int(b) for a, b in v.items()})
            for k, v in (extra.get("held_by_model") or {}).items()}),
        ceilings=MappingProxyType({k: int(v) for k, v in json.loads(row[10]).items()}),
        prices=MappingProxyType({k: (int(v[0]), int(v[1]))
                                 for k, v in json.loads(row[11]).items()}),
        sessions_with_model_use=extra.get("sessions_with_model_use"),
        plan_version=row[12], written_at_utc=_parse_ts(row[13]))


# ------------------------------------------------------------------- display
def _dollars(micro: int, places: int = 4) -> str:
    return f"${micro / 1_000_000:.{places}f}"


def plan_line(plan: Plan, sessions_with_model_use: int | None = None) -> str:
    """One line for the panel and the 08:50 check.

    The expected cost is **never** printed from fewer than thirty sessions:
    ``INSUFFICIENT (n=k of 30 sessions)``. Past thirty it names the count and no
    figure, because this module forecasts nothing and a number printed here would
    be one it did not measure.
    """
    n = plan.sessions_with_model_use if sessions_with_model_use is None else sessions_with_model_use
    day = plan.market_date
    head = day.strftime("%a %-d %b %Y") if day else "no date"
    if plan.state == "NO_SESSION":
        return f"{head} · NO_SESSION · {plan.reason} · no calls"
    if plan.state == "OFF":
        return f"{head} · OFF · {plan.reason} · no calls"
    opens = plan.session_open_utc.astimezone(ET).strftime("%H:%M") if plan.session_open_utc else "?"
    closes = (plan.session_close_utc.astimezone(ET).strftime("%H:%M")
              if plan.session_close_utc else "?")
    models = " · ".join(
        f"{m.split('/', 1)[-1]} {_dollars(rin, 3)}/{_dollars(rout, 3)}"
        for m, (rin, rout) in sorted(plan.prices.items()))
    expected = (f"INSUFFICIENT (n={n or 0} of {INSUFFICIENT_FLOOR} sessions)"
                if n is None or n < INSUFFICIENT_FLOOR
                else f"recorded over n={n} sessions (not forecast here)")
    return (f"{head} · session {opens}-{closes} ET ({plan.minutes} min) · {models} · "
            f"reasoning off · HELD {plan.held_calls} calls / {plan.held_tokens:,} tokens / "
            f"{_dollars(plan.held_usd_micro)} · ceilings {plan.ceilings['day_calls']} / "
            f"{plan.ceilings['day_tokens']:,} / {_dollars(plan.ceilings['day_usd_micro'], 2)} · "
            f"expected {expected} · {plan.state}"
            + (f" ({plan.reason})" if plan.reason else ""))

