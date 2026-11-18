"""LEARNING-LOOP T3.6, review finding F1 (17 Nov 2026): the gate was said to open once a loop rule
passed all its tests, and with today's code it can never open.

The mistake. CLAUDE.md, the boot line and the resolution module's docstring said "Apply refuses
every `long_term` proposal until a loop rule passes all tests (2027 at the earliest)". That reads
as a gate that opens. But Apply (`resolve_proposal`) takes only the keys in
`TUNABLE_KEYS["long_term"]`, and a rule's `paper_setting` may hold only the keys in
`PAPER_SETTING_KEYS`. The two sets do not meet, so no approved promotion can match an Apply.

This test holds the two facts together. If a list changes, the first assertion fails and the text
must be read again. If the text drops the caveat, the second assertion fails.
"""
from __future__ import annotations

import pathlib

from tbot.learning import long_term_proposal_resolution, rule_loop_boot
from tbot.learning.tier_promotion import TUNABLE_KEYS
from tbot.shadow_learning.rules.vocabulary import PAPER_SETTING_KEYS

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = " ".join((ROOT / "CLAUDE.md").read_text().split())

CAVEAT = (
    "With today's code this never happens. Apply takes only `long_term_stop_fraction`, "
    "`long_term_take_profit_fraction` and `long_term_target_dte`; a rule's `paper_setting` may "
    "hold only `long_term_min_dte`, `long_term_max_dte` or `long_term_max_fires_per_day` "
    "(`tbot.shadow_learning.rules.vocabulary.PAPER_SETTING_KEYS`). No approved promotion can "
    "match an Apply, so Apply refuses every `long_term` proposal until one of the two lists "
    "changes, and each list changes only by a reviewed code change. The operator was asked on 17 "
    "Nov 2026 (D4, decision P27), and his answer is read as keep as built (the entry after this "
    "one)."
)
PROMISE = "until a loop rule passes all tests"


def test_the_gate_was_said_to_open_while_no_rule_can_carry_an_apply_key():
    """No key a rule may set is a key Apply takes. If this fails, a rule CAN carry an Apply key:
    read every place that says the gate never opens (CLAUDE.md, the boot line, the docstring)."""
    assert set(PAPER_SETTING_KEYS).isdisjoint(TUNABLE_KEYS["long_term"]), (
        sorted(set(PAPER_SETTING_KEYS) & set(TUNABLE_KEYS["long_term"])))


def test_the_two_lists_are_the_ones_the_text_names():
    assert set(TUNABLE_KEYS["long_term"]) == {
        "long_term_stop_fraction", "long_term_take_profit_fraction", "long_term_target_dte"}
    assert set(PAPER_SETTING_KEYS) == {
        "long_term_min_dte", "long_term_max_dte", "long_term_max_fires_per_day"}


def test_claude_md_said_the_gate_opens_without_saying_it_never_does():
    assert CAVEAT in CLAUDE


def test_every_promise_in_claude_md_carries_the_caveat():
    """The phrase may appear only as the plan's P5 wording, with the caveat right behind it."""
    start = 0
    found = 0
    while (at := CLAUDE.find(PROMISE, start)) != -1:
        found += 1
        assert "With today's code this never happens." in CLAUDE[at:at + 700], CLAUDE[at - 80:at + 120]
        start = at + 1
    assert found >= 1


def test_the_boot_line_said_the_gate_opens():
    text = rule_loop_boot._GATE_ON
    assert PROMISE not in text and "2027" not in text, text
    for key in (*TUNABLE_KEYS["long_term"], *PAPER_SETTING_KEYS):
        assert key in text, (key, text)
    assert "refuses every long_term proposal" in text, text


def test_the_resolution_docstring_said_the_gate_opens():
    doc = long_term_proposal_resolution.__doc__
    flat = " ".join(doc.split())
    assert PROMISE not in flat and "2027 at the earliest" not in flat
    assert "PAPER_SETTING_KEYS" in flat
    assert "refuses every" in flat and "long_term" in flat
