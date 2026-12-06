"""The `exit_detail` texts the engine and the exit rules really write, produced by the producing code.

Shared by `tests/test_p21_page_honesty.py` and `tests/test_p21_fix_round.py`: a page test that matches text
another module writes takes that text from the module (docs/LESSONS.md, 20 Nov 2026), never a typed string.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
from pathlib import Path

from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import LongTermProfile
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.risk.exits import GivebackReading, giveback_look_text

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "src" / "tbot" / "engine.py"
EXIT_ARMS = ROOT / "src" / "tbot" / "risk" / "exit_arms.py"
NOW = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
OPENED = dt.datetime(2026, 9, 3, 10, 0, tzinfo=ET)
PROFILE = LongTermProfile(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14, target_dte=28,
                          max_dte=90, take_profit_fraction=0.15, stop_fraction=0.25, max_hold_days=45,
                          max_fires_per_day=2, event_flatten_lead_days=3)
BASE = dict(now=NOW, entry_price=10.0, mark=10.0, sellable=None, opened_at=OPENED,
            expiry=dt.date(2026, 10, 30), config={}, next_event_date=None, printed_bid=None,
            quote_age_s=None, profile=PROFILE)


def source_texts(path: Path) -> list[str]:
    """Every string literal of a module, an f-string as its constant parts joined (a hole is dropped)."""
    out: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
        elif isinstance(node, ast.JoinedStr):
            out.append("".join(v.value for v in node.values
                               if isinstance(v, ast.Constant) and isinstance(v.value, str)))
    return out


def decide_detail(**kw) -> str:
    return lte.decide(**{**BASE, **kw}).detail


def blocked_openings() -> dict[str, str]:
    """The four `exit_detail` openings `long_term_exits.decide` writes for a lot it holds for want of a fresh
    printed bid, each produced by the real function."""
    return {
        "event flatten": decide_detail(next_event_date=dt.date(2026, 9, 5)),
        "max hold": decide_detail(opened_at=NOW - dt.timedelta(days=46)),
        "same-day sale": decide_detail(profile=dataclasses.replace(PROFILE, same_day_only=True),
                                       opened_at=NOW - dt.timedelta(days=1), close_before_end_min=20.0),
        "plain": decide_detail(),
    }


def healthy_hold() -> str:
    """The lot's own words when the rules looked at a fresh printed bid and found nothing to do."""
    return decide_detail(sellable=10.0, printed_bid=10.0, quote_age_s=5.0)


def target_detail() -> str:
    """The lot's own words when the target fired (a rung that has fired, so the lot is being sold)."""
    return decide_detail(sellable=12.0, printed_bid=12.0, quote_age_s=5.0)


def held_read_suffix() -> str:
    """What the engine appends when the in-cycle held read WORKED: " | priced off " + the read's label.
    Both pieces are read off engine.py: the join at the `last_exit_look` write, and the label's f-string
    (`webull held read {age}s measured`, its hole filled with 7 here)."""
    texts = source_texts(ENGINE)
    assert " | priced off " in texts, "engine.py no longer appends ' | priced off '"
    label = next(t for t in texts if t.startswith("webull held read") and "measured" in t)
    return " | priced off " + label.replace("read ", "read 7", 1)


def giveback_waiting_note() -> str:
    why = next(t for t in source_texts(EXIT_ARMS) if t == "no fresh printed bid this cycle")
    reading = GivebackReading(fired=None, bid=None, previous_bid=None, peak_bid=None, armed=False,
                              eligible=True, why=why)
    return giveback_look_text(reading, paid=5.0, gate_dollars=5.0)
