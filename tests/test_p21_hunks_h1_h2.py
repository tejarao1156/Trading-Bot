"""Hunks H1 and H2 of the 20-21 Nov night build: `app._refusal_code` (UIS-6) and
`app._report_macd_rsi` (LEARN-8). Group G1 wrote them as text (INTEGRATOR-HUNKS.md); `src/tbot/app.py`
belongs to group G2, so these tests are RED in group G1's worktree and turn green when the integrator
applies the hunks after G2 merges. They were run green on a scratch copy with both hunks applied.

The engine's lines are read off its source (never typed here), so a rewording there fails a test
instead of silently going back to NO_CANDIDATE.
"""
import ast
import logging
from pathlib import Path

from tbot import app as app_module
from tbot.app import _refusal_code
from tbot.config import load_config
from tbot.web.api import _refusal_plain

ENGINE = Path(__file__).resolve().parents[1] / "src" / "tbot" / "engine.py"


def _literal_openings() -> list[str]:
    """The leading literal text of every string and f-string in engine.py."""
    out: list[str] = []
    for node in ast.walk(ast.parse(ENGINE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
        elif isinstance(node, ast.JoinedStr) and node.values:
            out.append("".join(v.value for v in node.values
                               if isinstance(v, ast.Constant) and isinstance(v.value, str)))
    return out


def _engine_line(fragment: str) -> str:
    """One engine literal containing ``fragment``, completed the way the engine completes it."""
    for text in _literal_openings():
        if fragment in text:
            return text
    raise AssertionError(f"engine.py no longer writes {fragment!r}")


def test_a_held_read_failure_was_filed_as_nothing_worth_buying():
    failed = _engine_line("HELD READ FAILED: the in-cycle read of")
    assert _refusal_code(failed) == "EXIT_BLOCKED", "a held read that raised was NO_CANDIDATE"
    # the act-mode finding: "HELD READ: <occ> has no fresh chain quote and the in-cycle read gave
    # nothing to sell on (...)". It is written as f"{tag}: {occ} ..." with tag "HELD READ".
    act = "HELD READ: TSLA261218P00300000 has no fresh chain quote and the in-cycle read gave nothing to sell on (x)."
    assert any("has no fresh chain quote and the in-cycle read gave" in t for t in _literal_openings())
    assert _refusal_code(act) == "EXIT_BLOCKED"
    # the shadow variant decides nothing: it is a step that produced nothing, not a blocked exit
    shadow = "HELD READ (shadow, decides nothing): TSLA261218P00300000 has no fresh chain quote (x)."
    assert _refusal_code(shadow) == "STAGE_ERROR"


def test_a_cycle_with_no_chain_snapshot_was_filed_as_nothing_worth_buying():
    line = _engine_line("no chain snapshot this cycle")
    assert _refusal_code(line) == "STAGE_ERROR"


def test_an_entry_that_filled_nothing_was_filed_as_nothing_worth_buying():
    # engine.py writes f"{occ}: the entry filled nothing -- the venue finished it {status}{why}; ..."
    assert any("the entry filled nothing" in t for t in _literal_openings()), \
        "engine.py no longer writes 'the entry filled nothing'"
    line = ("TSLA261218P00300000: the entry filled nothing -- the venue finished it cancelled; "
            "nothing was bought")
    code = _refusal_code(line)
    assert code == "ENTRY_NOT_FILLED"
    plain = _refusal_plain(code)
    assert plain and "filled nothing" in plain
    assert plain != _refusal_plain("NO_CANDIDATE"), "it must not read as 'nothing worth buying'"


def test_the_codes_that_were_already_filed_stay_where_they_were():
    assert _refusal_code("long_term: proposed TSLA261218P00300000") == "NO_CANDIDATE"
    assert _refusal_code("EXIT NOT SENT: x") == "EXIT_BLOCKED"
    assert _refusal_code("news: boom") == "STAGE_ERROR"


# ------------------------------------------------------------------ H2: the MACD/RSI boot line
def test_the_boot_line_said_paper_money_for_a_shadow_strategy(caplog):
    shipped = load_config({})
    assert shipped["macd_rsi_mode"] == "shadow", "the shipped default moved; re-read this test"
    with caplog.at_level(logging.INFO):
        line = app_module._report_macd_rsi(shipped, dict(shipped), {}, {}, bar_stage_mode="on")
    for needle in ("SHADOW", "sends no order", "NOT a measured edge", "set macd_rsi_enabled to false",
                   "macd_rsi_take_profit_dollars=", "macd_rsi_min_dte=", "[default]"):
        assert needle in line, needle
    for stale in ("on PAPER money", "Every order goes through the risk rules", "21 Oct"):
        assert stale not in line, f"a shadow strategy's boot line still says {stale!r}"
    acting = {**shipped, "macd_rsi_mode": "act"}
    line = app_module._report_macd_rsi(acting, dict(acting), {}, {}, bar_stage_mode="on")
    for needle in ("on PAPER money", "Every order goes through the risk rules", "R17", "NOT a measured edge"):
        assert needle in line, needle
    assert "SHADOW" not in line
    odd = {**shipped, "macd_rsi_mode": "typo"}
    line = app_module._report_macd_rsi(odd, dict(odd), {}, {}, bar_stage_mode="on")
    assert "SHADOW" in line and "'typo'" in line, "an unreadable mode was read as acting"
