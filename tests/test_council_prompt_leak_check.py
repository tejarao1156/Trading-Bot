"""The council's send path (`_council_ask_panel`) gets the same `leaks_account_state`
backstop `_run_daily_review` already has (RUN-COUNCIL-NOW, Part C, 15 Nov 2026) -- found
missing while enriching the prompt with real trade/market data: `_post_council` only ever
called `redact(...)`, never this backstop, leaving the council's send path less protected
than the sibling feature this override claims to mirror "wholesale."

Confirmed real, not hypothetical: `tbot.llm.client.ACCOUNT_PATTERNS` includes a bare OCC-
symbol pattern -- exactly the shape `decompose_occ` exists to keep off the wire. This proves
the backstop actually catches something concrete if the primary defense (decomposition)
were ever bypassed by a future edit, not just a theoretical check.
"""
from tbot.llm.client import leaks_account_state
from tbot.llm.param_council import AggregateVerdict
from tbot.llm.shadow import Shadow


def test_leaks_account_state_really_does_catch_a_raw_occ_symbol():
    """Grounds the whole test file: confirms the backstop's trigger condition is real,
    not assumed."""
    assert leaks_account_state("a position in TSLA261106C00390000 was closed")


def test_council_ask_panel_refuses_outright_when_the_built_prompt_leaks(monkeypatch):
    """Refused, never scrubbed -- the same choice daily_review's own backstop makes.
    Simulates the primary defense (decomposition) having been bypassed by some future
    edit, confirming THIS backstop still catches it independently."""
    import tbot.llm.shadow as shadow_module

    monkeypatch.setattr(
        shadow_module, "build_prompt",
        lambda *a, **k: "a position in TSLA261106C00390000 was closed at a loss")
    monkeypatch.setattr(Shadow, "_council_full_context",
                        lambda self, row, day: ({}, None, None))

    posted = []
    monkeypatch.setattr(Shadow, "_post_council",
                        lambda self, model, prompt, row, day: posted.append(model) or
                        (200, "{}"))

    shadow = Shadow.__new__(Shadow)   # no real __init__ needed: _council_ask_panel only
                                      # touches self._council_full_context/_post_council,
                                      # both stubbed above
    asked, answers, verdict = shadow._council_ask_panel(
        panel=["fake-model"], row=_FakeRow(), now=None, day=None)

    assert posted == [], "no model may be called once the prompt is known to leak"
    assert asked == 0
    assert answers == []
    assert verdict is AggregateVerdict.INSUFFICIENT_PANEL


class _FakeRow:
    strategy = "macd_rsi"
    key = "macd_rsi_rsi_low"
    current_value = 30.0
    proposed_value = 25.0
    trading_days_spanned = None
    independent_n = None
