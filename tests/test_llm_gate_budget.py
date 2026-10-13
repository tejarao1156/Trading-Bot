"""The day's model budget is held before the open, from code, and never adapts.

Build group L1 LLM-GATE, the plan half. The operator's second constraint is that
the cost is analysed and a budget held BEFORE trading starts. Every figure below
is recomputed here in plain integers rather than read back from the code under
test, so an error in the arithmetic is not an error the test shares.

Pinned prices, in micro-dollars per million tokens: MiMo Pro 435,000 in and
870,000 out; Jev 42,000 in and 0 out (output is free).
Per-call caps, input/output tokens:
    chat      news 600/24    drive 800/24    canary 200/16   (the operator's output caps)
    decision  news 1000/256  drive 1200/160  canary 500/160
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import math
import pathlib

import pytest
from _llm_gate_support import JEV, MIMO, MON, build_rig, egress_request, et, settings

from tbot.config import DEFAULTS, load_config
from tbot.llm import hours
from tbot.llm.budget import LlmSettings, compute_plan, plan_line, read_plan, write_plan
from tbot.llm.gate import Refusal
from tbot.llm.hours import Use
from tbot.llm.spend import open_llm_db
from tbot.market_calendar import session_for
from tbot.storage.config_table import BOUNDS, NEVER_SHARED, validate_overlay

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"

NEW_KEYS = (
    "llm_shadow_enabled", "llm_window_start_et", "llm_preopen_enabled",
    "llm_mimo_enabled", "llm_jev_enabled", "llm_decision_path",
    "llm_day_ceiling_usd", "llm_day_ceiling_tokens", "llm_day_ceiling_calls",
    "llm_month_ceiling_usd", "llm_cap_news", "llm_cap_drive", "llm_cap_canary",
    "llm_news_per_hour_cap", "llm_window_end_margin_min", "llm_call_timeout_s",
    "llm_max_completion_tokens",
)
OLD_KEYS = {"llm_enabled", "llm_daily_call_cap", "llm_spend_ceiling_usd",
            "llm_timeout_s", "llm_cycle_budget_s"}

CHRISTMAS_EVE = dt.date(2026, 12, 24)    # a 13:00 close: 210 minutes


def _micro(tokens_in: int, tokens_out: int, rate_in: int, rate_out: int) -> int:
    """Whole micro-dollars, rounded up, in integers only."""
    return -(-(tokens_in * rate_in + tokens_out * rate_out) // 1_000_000)


# (use) -> (chat in, chat out, decision in, decision out, base cap)
CAPS = {"NEWS": (600, 24, 1000, 256, 24), "DRIVE": (800, 24, 1200, 160, 8),
        "CANARY": (200, 16, 500, 160, 2)}


def _held(model: str, scale_news: int = 24, scale_drive: int = 8, canary: int = 2):
    """(calls, tokens, micro-dollars) held for one model at the given caps."""
    counts = {"NEWS": scale_news, "DRIVE": scale_drive, "CANARY": canary}
    calls = tokens = micro = 0
    for use, n in counts.items():
        cin, cout, din, dout, _ = CAPS[use]
        if model == MIMO:
            tin, tout, rin, rout = cin, cout, 435_000, 870_000
        else:
            tin, tout, rin, rout = din, dout, 42_000, 0
        calls += n
        tokens += n * (tin + tout)
        micro += n * _micro(tin, tout, rin, rout)
    return calls, tokens, micro


# ----------------------------------------------------------------- no session
@pytest.mark.parametrize("day", [
    dt.date(2026, 7, 3), dt.date(2026, 11, 26), dt.date(2026, 12, 25), dt.date(2026, 10, 10),
])
def test_a_model_budget_was_planned_for_a_day_the_exchange_was_shut(tmp_path, day):
    assert session_for(day) is None, "this date must be a day the exchange is shut"
    plan = compute_plan(None, settings(), 0, market_date=day)
    assert plan.state == "NO_SESSION"
    assert dict(plan.caps) == {"NEWS": 0, "DRIVE": 0, "CANARY": 0}
    assert (plan.held_calls, plan.held_tokens, plan.held_usd_micro) == (0, 0, 0)
    assert plan.armed is False
    # And the row is written, so a reader can tell "shut" from "never planned".
    conn = open_llm_db(tmp_path / "llm.sqlite3")
    assert write_plan(conn, plan, now=et(8, 45, day=day), clock=lambda: et(8, 45, day=day)) is True
    assert read_plan(conn, day).state == "NO_SESSION"
    conn.close()


# ------------------------------------------------------------ the plan row's use
def test_a_model_call_was_made_with_no_budget_held_for_the_day(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(9, 45), plan=False)
    assert rig.gate.admit(egress_request(call_key="a")).refusal is Refusal.NO_PLAN

    # Written strictly BEFORE the open, or it does not count: 09:31 is late, and so
    # is 09:30:00 itself.
    for written in (et(9, 31), et(9, 30, 0)):
        rig2 = build_rig(tmp_path / f"late-{written.minute}", monkeypatch, now=et(9, 45),
                         plan_written=written)
        assert rig2.gate.admit(egress_request(call_key="b")).refusal is Refusal.PLAN_LATE
    rig3 = build_rig(tmp_path / "ontime", monkeypatch, now=et(9, 45),
                     plan_written=et(9, 29, 59, micro=999_999))
    assert rig3.gate.admit(egress_request(call_key="c")).ok


def test_a_plan_that_was_not_armed_admitted_a_call(tmp_path, monkeypatch):
    # A plan written while the budget was 0 says OFF; fixing the configuration
    # later does not arm today's row, because the row is write-once.
    rig = build_rig(tmp_path, monkeypatch, now=et(9, 45), plan=False, llm_day_ceiling_usd=0.0)
    from _llm_gate_support import write_day_plan
    write_day_plan(rig, written=et(8, 45))
    assert read_plan_state(rig) == "OFF"
    rig.set_settings()           # the configuration is repaired
    assert rig.gate.admit(egress_request()).refusal is Refusal.PLAN_NOT_ARMED


def read_plan_state(rig) -> str:
    return rig.ledger.read_plan(rig.day).state


def test_the_budget_projection_could_import_the_model_client():
    tree = ast.parse((SRC / "llm" / "budget.py").read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
            imported.update(f"{node.module}.{a.name}" for a in node.names)
    forbidden = ("tbot.llm.client", "tbot.llm.egress", "tbot.llm.decision", "tbot.llm.router",
                 "tbot.llm.gate", "tbot.llm.spend", "tbot.llm.quota", "tbot.llm.catalog",
                 "httpx", "requests")
    bad = sorted(n for n in imported for f in forbidden if n == f or n.startswith(f + "."))
    assert not bad, f"the budget projection reaches for the network: {bad}"


# --------------------------------------------------------------- unknown input
@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), "5", True])
def test_an_unknown_input_became_a_zero_or_infinite_budget(value):
    cfg = settings(llm_day_ceiling_usd=value)
    assert not cfg.armed
    assert "llm_day_ceiling_usd" in cfg.off_reason and "unknown input" in cfg.off_reason
    assert isinstance(cfg.day_usd_micro, int)
    assert math.isfinite(cfg.day_usd_micro) and cfg.day_usd_micro == 0
    plan = compute_plan(session_for(MON), cfg, 0)
    assert plan.state == "OFF" and "llm_day_ceiling_usd" in plan.reason
    assert dict(plan.caps) == {"NEWS": 0, "DRIVE": 0, "CANARY": 0}


def test_a_count_that_was_not_a_whole_number_is_unknown_input():
    for bad in ("24", 2.5, True, None):
        cfg = settings(llm_cap_news=bad)
        assert not cfg.armed and "llm_cap_news" in cfg.off_reason, bad


def test_the_shipped_configuration_is_armed_and_unremarkable():
    cfg = LlmSettings.from_config(load_config(env={}))
    assert cfg.armed and cfg.problems == ()
    assert (cfg.day_usd_micro, cfg.day_tokens, cfg.day_calls) == (100_000, 60_000, 40)
    assert cfg.month_usd_micro == 2_500_000
    assert (cfg.cap_news, cfg.cap_drive, cfg.cap_canary, cfg.news_per_hour_cap) == (24, 8, 2, 6)
    assert (cfg.window_end_margin_min, cfg.call_timeout_s) == (30.0, 30.0)
    assert (cfg.shadow_enabled, cfg.mimo_enabled, cfg.jev_enabled) == (True, True, True)
    assert cfg.decision_path == "v1_systemone"


# ---------------------------------------------------------- the worst case, held
def test_the_held_budget_matches_an_independent_integer_recomputation():
    plan = compute_plan(session_for(MON), settings(), 0)
    assert plan.state == "ARMED" and plan.reason == ""
    assert dict(plan.caps) == {"NEWS": 24, "DRIVE": 8, "CANARY": 2}
    assert plan.factor == (1, 1)
    # Per-call reservations at the caps, whole micro-dollars rounded up.
    assert [_micro(*args) for args in
            ((600, 24, 435_000, 870_000), (800, 24, 435_000, 870_000),
             (200, 16, 435_000, 870_000))] == [282, 369, 101]
    assert [_micro(*args) for args in
            ((1000, 256, 42_000, 0), (1200, 160, 42_000, 0), (500, 160, 42_000, 0))] \
        == [42, 51, 21]
    assert _held(MIMO) == (34, 22_000, 9_922)
    assert _held(JEV) == (34, 42_344, 1_458)
    held = plan.held_by_model
    assert (held[MIMO]["calls"], held[MIMO]["tokens"], held[MIMO]["usd_micro"]) == (34, 22_000, 9_922)
    assert (held[JEV]["calls"], held[JEV]["tokens"], held[JEV]["usd_micro"]) == (34, 42_344, 1_458)
    # Dollars are combined, calls and tokens are per model.
    assert plan.held_usd_micro == 9_922 + 1_458 == 11_380
    assert (plan.held_calls, plan.held_tokens) == (34, 42_344)
    assert plan.held_usd_micro < 100_000, "far inside the daily ceiling"


def test_the_budget_reserve_vanished_when_no_story_was_forecast():
    """The held budget is the worst case at the caps, never a forecast: a forecast
    of zero stories held nothing, and the 11:00 story could not then be read."""
    empty = compute_plan(session_for(MON), settings(), 0)
    busy = compute_plan(session_for(MON), settings(), 29)
    assert empty.held_usd_micro == busy.held_usd_micro == 11_380
    assert empty.held_calls == 34 > 0
    assert dict(empty.caps) == dict(busy.caps)


def test_the_model_budget_adapted_to_nine_sessions():
    plans = {n: compute_plan(session_for(MON), settings(), n) for n in (0, 9, 29, 30, 200)}
    assert len({tuple(sorted(p.caps.items())) for p in plans.values()}) == 1
    assert len({p.held_usd_micro for p in plans.values()}) == 1
    assert "INSUFFICIENT (n=0 of 30 sessions)" in plan_line(plans[0])
    assert "INSUFFICIENT (n=9 of 30 sessions)" in plan_line(plans[9], 9)
    assert "INSUFFICIENT" in plan_line(plans[29], 29)
    assert "INSUFFICIENT" not in plan_line(plans[30], 30)


def test_the_plan_line_names_the_held_budget_and_the_ceilings():
    line = plan_line(compute_plan(session_for(MON), settings(), 0))
    for needle in ("Mon 5 Oct 2026", "09:30-16:00 ET (390 min)", "mimo-v2.6-pro",
                   "jev-1.13-20260917", "reasoning off", "HELD 34 calls / 42,344 tokens",
                   "$0.0114", "ceilings 40 / 60,000 / $0.10", "ARMED"):
        assert needle in line, (needle, line)


def test_a_zero_model_budget_was_read_as_no_limit():
    zero = settings(llm_day_ceiling_usd=0.0)
    assert not zero.armed and "budget 0" in zero.off_reason
    assert compute_plan(session_for(MON), zero, 0).state == "OFF"
    assert not settings(llm_day_ceiling_tokens=0).armed
    assert not settings(llm_day_ceiling_calls=0).armed
    assert not settings(llm_month_ceiling_usd=0.0).armed

    negative = settings(llm_day_ceiling_usd=-1.0)
    assert negative.day_usd_micro == -1_000_000, "a negative is kept as written"
    assert not negative.armed and "refuses everything" in negative.off_reason
    plan = compute_plan(session_for(MON), negative, 0)
    assert plan.state == "OFF" and dict(plan.caps) == {"NEWS": 0, "DRIVE": 0, "CANARY": 0}
    assert settings(llm_day_ceiling_tokens=-5).day_tokens == -5


def test_a_plan_over_the_ceiling_was_armed_at_full_size():
    # A ceiling of 5,000 micro-dollars is below the 11,380 the caps could cost.
    cfg = settings(llm_day_ceiling_usd=0.005)
    plan = compute_plan(session_for(MON), cfg, 0)
    assert plan.state == "ARMED_REDUCED"
    assert "ceiling" in plan.reason and "scaled" in plan.reason

    # The expected caps, by brute force: the largest common factor in thousandths
    # whose worst case fits.  One MiMo+Jev news call costs 282+42, a drive call
    # 369+51 and a canary 101+21, all in micro-dollars.
    expected = None
    for step in range(1000, -1, -1):
        news, drive = 24 * step // 1000, 8 * step // 1000
        if news * 324 + drive * 420 + 2 * 122 <= 5_000:
            expected = (news, drive)
            break
    assert expected is not None and expected != (24, 8)
    assert (plan.caps["NEWS"], plan.caps["DRIVE"], plan.caps["CANARY"]) == (*expected, 2)
    assert plan.held_usd_micro <= 5_000 < 11_380
    # The canary is exempt from scaling.
    assert plan.caps["CANARY"] == 2

    # A ceiling below the canary alone arms nothing.
    tiny = compute_plan(session_for(MON), settings(llm_day_ceiling_usd=0.0001), 0)
    assert tiny.state == "OFF" and "canary" in tiny.reason


def test_the_cap_was_scaled_by_the_whole_session_not_the_use_window():
    """A 13:00 close has a use window of (210 - 30) minutes against (390 - 30) on a
    full day: one half, exactly. Scaling by the session's 210/390 gives 0.538."""
    session = session_for(CHRISTMAS_EVE)
    assert session.minutes == 210
    plan = compute_plan(session, settings(llm_cap_news=30, llm_cap_drive=10), 0)
    assert plan.factor == (1, 2)
    assert (plan.caps["NEWS"], plan.caps["DRIVE"], plan.caps["CANARY"]) == (15, 5, 2)
    default = compute_plan(session, settings(), 0)
    assert (default.caps["NEWS"], default.caps["DRIVE"]) == (12, 4)
    assert _held(MIMO, 12, 4) == (18, 12 * 624 + 4 * 824 + 2 * 216, 5_062)
    assert default.held_by_model[MIMO]["usd_micro"] == 5_062
    assert default.held_by_model[JEV]["usd_micro"] == 12 * 42 + 4 * 51 + 2 * 21 == 750
    assert default.held_usd_micro == 5_812


def test_one_models_cap_reduction_broke_the_paired_subjects():
    """Both models answer the same subjects, so a reduction applies to both by ONE
    factor. A per-model factor left MiMo asking 34 questions and Jev 20."""
    # 30,000 tokens binds only Jev (42,344 held); MiMo holds 22,000.
    plan = compute_plan(session_for(MON), settings(llm_day_ceiling_tokens=30_000), 0)
    assert plan.state == "ARMED_REDUCED"
    mimo, jev = plan.held_by_model[MIMO], plan.held_by_model[JEV]
    assert mimo["calls"] == jev["calls"] < 34
    assert jev["tokens"] <= 30_000 < 42_344
    assert mimo["tokens"] < 22_000, "MiMo was reduced with Jev, so the pairs still match"


def test_the_plan_row_is_written_once_and_a_higher_configuration_never_raises_it(tmp_path):
    conn = open_llm_db(tmp_path / "llm.sqlite3")
    low = compute_plan(session_for(MON), settings(llm_cap_news=10), 0)
    high = compute_plan(session_for(MON), settings(llm_cap_news=24), 0)
    assert write_plan(conn, low, now=et(8, 45), clock=lambda: et(8, 45)) is True
    assert write_plan(conn, high, now=et(8, 50), clock=lambda: et(8, 50)) is False
    row = read_plan(conn, MON)
    assert row.caps["NEWS"] == 10 and row.written_at_utc == et(8, 45).astimezone(dt.UTC)
    conn.close()


# -------------------------------------------- the effective cap is min(plan, config)
def test_a_cap_raised_during_the_session_was_obeyed_at_once(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch)
    rig.set_settings(llm_cap_drive=20)        # raised mid-session: nothing changes today
    for i in range(8):
        assert rig.gate.admit(egress_request(use=Use.DRIVE, call_key=f"d{i}")).ok, i
    ninth = rig.gate.admit(egress_request(use=Use.DRIVE, call_key="d8"))
    assert ninth.refusal is Refusal.USE_CAP, "a raised configuration reopened a held budget"

    # Lowered mid-session: it applies at the very next call.
    rig2 = build_rig(tmp_path / "two", monkeypatch)
    for i in range(2):
        assert rig2.gate.admit(egress_request(use=Use.DRIVE, call_key=f"d{i}")).ok
    rig2.set_settings(llm_cap_drive=2)
    assert rig2.gate.admit(egress_request(use=Use.DRIVE, call_key="d2")).refusal is \
        Refusal.USE_CAP


# --------------------------------------------------------------- configuration
def test_a_settings_row_switched_paid_models_on():
    accepted, complaints = validate_overlay({k: DEFAULTS[k] for k in NEW_KEYS}, DEFAULTS)
    assert accepted == {}, "a settings row can arm or loosen the model layer"
    assert len(complaints) == len(NEW_KEYS)
    for key in NEW_KEYS:
        assert key in NEVER_SHARED, key
    # Even a row that would LOOSEN a ceiling is refused, not clamped.
    accepted, _ = validate_overlay({"llm_day_ceiling_usd": 5.0, "llm_jev_enabled": True},
                                   DEFAULTS)
    assert accepted == {}


# The decision hook's keys (LLM-JEV). They are read by ``tbot.risk.jev_hook`` from the
# configuration the rules are handed, not by ``LlmSettings`` (which prices and gates
# CALLS), so they are named here rather than in ``NEW_KEYS``; each is host-only, and
# ``tests/test_jev_hook.py`` pins their defaults, their readers and that nothing reads
# the "raise" switch.
HOOK_KEYS = {"llm_jev_lower_enabled", "llm_jev_raise_enabled", "llm_jev_board_max_age_min"}


def test_every_llm_key_has_a_reader_and_a_bound():
    new = {k for k in DEFAULTS if k.startswith("llm_")} - OLD_KEYS
    assert new == set(NEW_KEYS) | HOOK_KEYS, \
        f"an llm_ key with no reader or no test: {sorted(new ^ (set(NEW_KEYS) | HOOK_KEYS))}"
    for key in HOOK_KEYS:
        assert key in NEVER_SHARED, f"{key} could be set from a settings row"
    base = load_config(env={})
    for key in NEW_KEYS:
        assert key in NEVER_SHARED and key not in BOUNDS, key
        broken = LlmSettings.from_config({**base, key: "not a usable value"})
        assert any(key in problem for problem in broken.problems), \
            f"{key} is in DEFAULTS and the validator does not read it"
    for key, value in (("llm_call_timeout_s", 1.0), ("llm_call_timeout_s", 121.0),
                       ("llm_max_completion_tokens", 15), ("llm_max_completion_tokens", 301),
                       ("llm_window_end_margin_min", 29.0), ("llm_window_end_margin_min", 121.0)):
        assert not settings(**{key: value}).armed, (key, value)
    for key, value in (("llm_call_timeout_s", 2.0), ("llm_call_timeout_s", 120.0),
                       ("llm_max_completion_tokens", 16), ("llm_max_completion_tokens", 300),
                       ("llm_window_end_margin_min", 30.0)):
        assert settings(**{key: value}).armed, (key, value)


def test_the_old_layers_keys_keep_their_meaning_and_are_never_reused():
    assert {k for k in DEFAULTS if k in OLD_KEYS} == OLD_KEYS
    source = (SRC / "llm" / "budget.py").read_text()
    for key in OLD_KEYS:
        assert f'"{key}"' not in source, f"{key} belongs to the old path"


def test_plan_dataclass_is_frozen():
    plan = compute_plan(session_for(MON), settings(), 0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        plan.state = "ARMED"            # type: ignore[misc]


def test_write_plan_rejects_a_stamp_differing_from_the_clock(tmp_path):
    from tbot.llm.spend import open_llm_db
    conn = open_llm_db(tmp_path / "llm.sqlite3")
    plan = compute_plan(session_for(MON), settings(), 0, market_date=MON)
    future_now = hours.wall_now() + dt.timedelta(seconds=5)
    with pytest.raises(ValueError, match="differ"):
        write_plan(conn, plan, now=future_now)


def test_no_src_call_passes_now_to_write_plan():
    import ast
    for path in sorted(SRC.rglob("*.py")):
        if path.name in ("budget.py", "spend.py"):
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", "") or getattr(node.func, "attr", "")
                if name == "write_plan":
                    now_kw = [kw for kw in node.keywords if kw.arg == "now"]
                    assert not now_kw, f"{path.name}:{node.lineno} passed now= to write_plan"
