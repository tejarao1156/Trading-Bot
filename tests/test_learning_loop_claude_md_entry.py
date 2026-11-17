"""LEARNING-LOOP's CLAUDE.md entries (17 Nov 2026), held to this file's own convention.

CLAUDE.md says every dated override entry carries the operator's words, the pin, the rollback,
the deployment order and a "not claimed" line. It also says an operator quotation must be his
words and not a paraphrase: on 13 Oct 2026 four quotations in section 4 turned out to be
paraphrases in quote marks (``docs/BUILD-STATUS.md``). These tests keep that from happening again
here: every quoted sentence of the entry must appear word for word in the plan's section 5, which
is in the repository (``docs/LEARNING-LOOP-PLAN-2026-11-16.md``).

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
PLAN = (ROOT / "docs" / "LEARNING-LOOP-PLAN-2026-11-16.md").read_text()


def _flat(text: str) -> str:
    return " ".join(text.split())


def _section(start: str, end: str) -> str:
    return CLAUDE[CLAUDE.index(start):CLAUDE.index(end)]


def _bullet(section: str, lead: str) -> str:
    """One top-level bullet of a section: from its lead to the next top-level bullet."""
    begin = section.index(lead)
    nxt = section.find("\n- **", begin + 1)
    return section[begin:] if nxt == -1 else section[begin:nxt]


SECTION_5 = _section("## 5. Learning integrity", "## 6. Failure and resilience")
SECTION_7 = _section("## 7. Interface", "## 8. Honesty")
LOOP = _flat(_bullet(SECTION_5, "- **The nightly learning loop and the Apply gate"))
DASHBOARD = _flat(_bullet(SECTION_7, "- **Apply, Reject and Sell, documented at last"))


def test_the_loop_entry_was_missing_a_part_the_file_demands():
    for needle in ("rule_loop_enabled", "rule_promotion_gate_enabled", "RULE_LOOP_PINNED",
                   "RULE_PROMOTION_GATE_PINNED", "Paper only, and enforced", "Boot line",
                   "Rollback", "rows to **set**", "bare `config_sync --apply`",
                   "Deployment order", "Not claimed", "standing_rollback_rows"):
        assert needle in LOOP, f"{needle!r} is missing from the LEARNING-LOOP entry"


def test_the_effect_of_the_gate_was_not_said_in_plain_words():
    assert ("Apply refuses every `long_term` proposal until a loop rule passes all tests "
            "(2027 at the earliest)") in LOOP


def test_an_operator_quotation_was_a_paraphrase():
    """Every sentence in quote marks that the entry attributes to the operator is in the plan,
    word for word (whitespace aside)."""
    plan = _flat(PLAN)
    quoted = [
        "Accept all recommended",
        "Covers P1-P3, P5-P12, P14-P15 and P19-P23: start the build, data purchases (you still "
        "arm each one), chain repair test only with no open positions, the Apply gate, models, "
        "caps, and the rest as recommended.",
        "can you start implementating one by one once all research done and before that make "
        "sure all are added to plan and ready. and ping every 1min into the plan and update the "
        "status",
    ]
    for words in quoted:
        assert words in LOOP, f"the entry no longer quotes: {words!r}"
        assert words in plan, f"the plan does not hold: {words!r}"
    # and the entry has no other long quotation hiding a paraphrase: every double-quoted run of
    # more than 12 words inside the operator-words paragraph is one of the above.
    paragraph = LOOP[LOOP.index("The operator's words"):LOOP.index("What the loop is")]
    for run in re.findall(r'"([^"]+)"', paragraph):
        if len(run.split()) > 12:
            assert run in quoted, run


def test_the_degraded_session_carry_rule_was_left_out_of_the_entry():
    carry = LOOP[LOOP.index("The degraded-session carry rule"):LOOP.index("The Apply gate (T3.6)")]
    for needle in ("no P&L is dropped", "carried into the next judged session's net",
                   "closes in a degraded session", "opened in a degraded session",
                   "not counted", "P6", "Accept all recommended"):
        assert needle in carry, f"{needle!r} is missing from the carry-rule paragraph"


def test_the_gate_said_dismiss_was_gated():
    assert "Dismiss is never gated" in LOOP


def test_section_7_still_documents_the_three_controls_and_the_gate():
    for needle in ("Apply", "Reject", "Sell", "/api/long_term/council_proposals/{key}/apply",
                   "/api/long_term/council_proposals/{key}/dismiss",
                   "/api/manual_close/{occ_symbol}/request", "rule_promotion_gate_enabled",
                   "WRITE_ROUTES_EXCEPTED", "tests/test_no_control_exists_anywhere_on_the_page.py"):
        assert needle in DASHBOARD, f"{needle!r} is missing from the section 7 entry"


def test_the_older_entries_were_amended_in_place_and_not_rewritten():
    """TRADE-LEARNING-LOOP and SHADOW-AUTO-PROMOTE keep their own words and gain a dated
    amendment (this file leaves history in place)."""
    flat = _flat(SECTION_5)
    assert flat.count("Amended 17 Nov 2026 (LEARNING-LOOP T3.6)") == 2
    assert "stays a human pop-up regardless of trade count" in flat
    assert "a human's own judgement where no Lab equivalent exists yet" in flat


def test_the_t56_automatic_switch_was_authorised_by_this_amendment():
    """The SHADOW-AUTO-PROMOTE amendment must say T5.6 is NOT authorised here: it needs its own
    dated entry when built."""
    flat = _flat(SECTION_5)
    assert "NOT built or authorised by this amendment" in flat
