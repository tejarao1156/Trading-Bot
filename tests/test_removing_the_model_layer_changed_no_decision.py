"""D12 (25 Nov 2026): removing the model layer changed no order, no decision and no exit.

The removal took out the bot's own model path (``app._agent_read``: a news-thesis veto that could only
drop a thesis), rule R19 (``r19_the_model_may_only_lower``, off by default, refusal-only, drive-only) and
everything that fed them. Neither ever sent a prompt on this host: the agent client was built with a gate
that refuses everything, and R19's switch was off. This test proves it the only way a removal can be
proved: the REAL ``Engine.tick`` is run on a fixed set of scenarios, on a paper and on a prod profile, and
what it did is compared with what the unchanged code did.

``tests/fixtures/model_layer_removal_golden.json`` was written by ``write_golden()`` below, run on the
code of ``af6915bf`` (the live head, with the model layer still in it). R19's own verdict (always a pass,
off by default) is the one thing left out of the comparison: the rule no longer exists, and one verdict
fewer is the whole intended difference. Every other verdict, with its detail text, every order, every
fill, every exit line and every error string must be equal.

Not covered here, and said plainly: ``meta["agent"]`` on a news order is written by ``app.py`` and is not
in the engine's output; it is pinned gone by ``tests/test_the_model_layer_is_gone.py``.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib

import pytest

from tbot.config import load_config
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.legacy_friday import LEGACY_FRIDAY
from tests.test_long_term_exit_isolation import OPEN, bought, engine_for, snapshot_of
from tests.test_risk_rules import quote

GOLDEN = pathlib.Path(__file__).parent / "fixtures" / "model_layer_removal_golden.json"
LEFT_OUT = {"R19"}
"""The one rule that left. Its verdict was always a pass with these inputs (off by default)."""
ADDED_AFTER = {"R23"}
"""Rules added AFTER the golden was written (27 Nov 2026, LONG-TERM-FIRST-ENTRY: R23 refuses a `long_term` buy before the open plus 20 minutes). The golden
predates them, so their verdicts are left out of the comparison, and `test_a_rule_added_after_the_golden_passed_in_every_scenario` asserts they PASSED in every
scenario (the clocks here are 10:00 and 11:00 ET, so R23 has nothing to refuse). Do not re-record the golden for them."""
ADDED_AFTER_SEEN: list[tuple[str, bool]] = []

PROFILES = {
    "paper": {},
    "prod": {"TBOT_PROFILE": "prod"},
}


def _config(profile: str) -> dict:
    return {**load_config(env=dict(PROFILES[profile])), **LEGACY_FRIDAY, "capital": 5000.0,
            "long_term_enabled": True, "long_term_same_day_only": False}


def _intent(q, *, strategy: str | None, limit: float, age: float = 60.0) -> OrderIntent:
    meta = {"strategy": strategy} if strategy else {}
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=limit, submitted_at=OPEN,
        profit_target=q.round_trip_friction() * 10, quote_age_s=age, underlying_age_s=5.0,
        meta=meta)


def _signature(result, engine) -> dict:
    ADDED_AFTER_SEEN.extend((v.rule, v.passed) for d in result.decisions for v in d.verdicts if v.rule in ADDED_AFTER)
    return {
        "level": str(result.level),
        "market_open": result.market_open,
        "candidates": result.candidates,
        "decisions": [
            {"allowed": d.allowed,
             "verdicts": [[v.rule, v.passed, v.detail] for v in d.verdicts
                          if v.rule not in LEFT_OUT | ADDED_AFTER]}
            for d in result.decisions],
        "orders": [
            {"status": str(o.status), "reject": o.reject_reason,
             "limit": o.intent.limit_price, "qty": o.intent.quantity,
             "legs": [[leg.quote.occ_symbol, str(leg.side)] for leg in o.intent.legs],
             "fills": [[f.occ_symbol, f.quantity, f.price, f.fees] for f in o.fills]}
            for o in result.orders],
        "exits": list(result.exits),
        "errors": list(result.errors),
        "exit_look": {k: list(v) for k, v in sorted(engine.last_exit_look.items())},
        "open_after": sorted(p.occ_symbol for p in engine.portfolio.open_positions),
    }


ENTRIES = {
    "clean_untagged": (dict(), None, 1.42, 60.0),
    "clean_drive": (dict(), "opening_drive", 1.42, 60.0),
    "clean_macd": (dict(), "macd_rsi", 1.42, 60.0),
    "clean_long_term": (dict(), "long_term", 1.42, 60.0),
    "wide_spread": (dict(bid=1.00, ask=1.60, last=1.30), "opening_drive", 1.62, 60.0),
    "too_dear": (dict(bid=8.90, ask=9.10, last=9.00), "opening_drive", 9.12, 60.0),
    "zero_dte": (dict(expiry=OPEN.date()), "opening_drive", 1.42, 60.0),
    "stale_quote": (dict(), "opening_drive", 1.42, 900.0),
}


def _entry(profile: str, name: str) -> dict:
    qkw, strategy, limit, age = ENTRIES[name]
    q = quote(**qkw)
    pf = Portfolio(starting_cash=5000.0)
    eng = engine_for(pf, snapshot_of(q, at=OPEN), now=OPEN, config=_config(profile),
                     propose=lambda *_: [_intent(q, strategy=strategy, limit=limit, age=age)])
    return _signature(eng.tick(OPEN), eng)


OCC = "TSLA260918C00380000"
EXITS = {
    # (bid, ask, paid, long_term lot?)
    "shared_at_target": (2.30, 2.34, 1.40, False),
    "shared_at_stop": (0.95, 0.99, 1.40, False),
    "shared_holding": (1.41, 1.45, 1.40, False),
    "long_term_at_target": (11.60, 11.70, 10.00, True),
    "long_term_at_stop": (7.90, 8.00, 10.00, True),
    "long_term_holding": (10.10, 10.20, 10.00, True),
}


def _exit(profile: str, name: str) -> dict:
    bid, ask, paid, lt = EXITS[name]
    q = quote(occ_symbol=OCC, bid=bid, ask=ask, last=(bid + ask) / 2, strike=380.0)
    pf = Portfolio(starting_cash=5000.0)
    opened = dt.datetime(2026, 9, 3, 10, 0, tzinfo=OPEN.tzinfo)
    bought(pf, OCC, paid, opened)
    kw = {}
    if lt:
        from tbot.paper_trading.storage.long_term_log import LongTermLog

        log = LongTermLog(path=None)
        log.note_entry(opened.date(), occ=OCC, filled_at=opened, side="call", qty=1)
        kw["long_term_lot"] = lambda pos: log.lot_side(pos) is not None
    eng = engine_for(pf, snapshot_of(q, at=OPEN), now=OPEN, config=_config(profile),
                     marks=lambda: {OCC: (bid + ask) / 2}, **kw)
    return _signature(eng.tick(OPEN), eng)


def signature() -> dict:
    out: dict = {}
    for profile in PROFILES:
        for name in ENTRIES:
            out[f"{profile}/entry/{name}"] = _entry(profile, name)
        for name in EXITS:
            out[f"{profile}/exit/{name}"] = _exit(profile, name)
    return out


def write_golden() -> None:                       # pragma: no cover - run once, on the old code
    GOLDEN.write_text(json.dumps(signature(), indent=1, sort_keys=True) + "\n")


@pytest.mark.skipif(not os.environ.get("TBOT_WRITE_D12_GOLDEN"),
                    reason="writes the golden file: only on the code before the removal")
def test_write_the_golden_file_under_the_suites_own_fixtures():   # pragma: no cover
    """The golden file is written from INSIDE pytest, so the suite's autouse fixtures (which pin
    the paper-loss switches and blank the environment) are in force exactly as they are when the
    comparison runs. Run once on the code of ``af6915bf``."""
    write_golden()


def _golden() -> dict:
    return json.loads(GOLDEN.read_text())


CASES = sorted(_golden()) if GOLDEN.exists() else []


def test_the_golden_file_exists_and_covers_both_profiles():
    assert GOLDEN.exists(), "run write_golden() on the code before the removal"
    keys = set(_golden())
    assert {k.split("/")[0] for k in keys} == {"paper", "prod"}
    assert len(keys) == len(PROFILES) * (len(ENTRIES) + len(EXITS))


def test_the_scenarios_actually_exercise_orders_refusals_and_exits():
    """A differential over scenarios that all do nothing proves nothing: both outcomes must occur."""
    gold = _golden()
    paper = {k: v for k, v in gold.items() if k.startswith("paper/")}
    assert any(v["orders"] for v in paper.values()), "no scenario placed an order"
    assert any(d["allowed"] is False for v in paper.values() for d in v["decisions"]), \
        "no scenario was refused by the rules"
    assert any(v["exits"] for v in paper.values()), "no scenario sold a lot"
    assert any(not v["exits"] and v["open_after"] for k, v in paper.items() if "/exit/" in k), \
        "no scenario held a lot"
    refusers = {r for v in gold.values() for d in v["decisions"]
                for r, passed, _ in d["verdicts"] if not passed}
    assert len(refusers) >= 3, f"too few distinct refusing rules exercised: {sorted(refusers)}"


def test_a_rule_added_after_the_golden_passed_in_every_scenario():
    """The rules added after the golden are left out of the comparison above; here they must PASS wherever they ran (and they ran: a long_term entry at
    10:00 ET meets R23), or the golden would hide a refusal the removal could not have caused."""
    ADDED_AFTER_SEEN.clear()
    signature()
    assert ADDED_AFTER_SEEN, "no scenario met a rule added after the golden"
    assert all(passed for _rule, passed in ADDED_AFTER_SEEN), [t for t in ADDED_AFTER_SEEN if not t[1]]


@pytest.mark.parametrize("case", CASES)
def test_the_engine_did_exactly_what_it_did_before_the_removal(case):
    profile, kind, name = case.split("/")
    now = (_entry if kind == "entry" else _exit)(profile, name)
    assert now == _golden()[case]
