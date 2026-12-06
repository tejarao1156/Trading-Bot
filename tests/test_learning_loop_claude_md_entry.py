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

from tests._model_layer_removed import read_unless_removed, removed_path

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
DECISIONS = _flat(_bullet(SECTION_5, "- **Learning-loop decisions D4 and D5"))
DASHBOARD = _flat(_bullet(SECTION_7, "- **Apply, Reject and Sell, documented at last"))


def test_the_loop_entry_was_missing_a_part_the_file_demands():
    for needle in ("rule_loop_enabled", "rule_promotion_gate_enabled", "RULE_LOOP_PINNED",
                   "RULE_PROMOTION_GATE_PINNED", "Paper only, and enforced", "Boot line",
                   "Rollback", "rows to **set**", "bare `config_sync --apply`",
                   "Deployment order", "Not claimed", "standing_rollback_rows"):
        assert needle in LOOP, f"{needle!r} is missing from the LEARNING-LOOP entry"


def test_the_gate_effect_was_quoted_as_the_plans_p5_and_then_corrected():
    """P5 is quoted as the plan states it (the plan holds it word for word, bold marks aside),
    and the correction of finding F1 follows it. The full caveat is held by
    `tests/test_the_gate_was_said_to_open_once_a_rule_passed_while_no_rule_can_carry_an_apply_key.py`."""
    p5 = ("Apply gate: Apply refuses every `long_term` proposal until a loop rule passes all "
          "tests (2027 at the earliest)")
    assert p5 in LOOP
    assert p5 in _flat(PLAN).replace("**", "")
    assert LOOP.index(p5) < LOOP.index("With today's code this never happens.")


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
    for needle in ("decided on 17 Nov 2026: keep as built (D5, decision P28)", "R3b-S12",
                   "no P&L is dropped",
                   "carried into the next judged session's net",
                   "closes in a degraded session", "opened in a degraded session",
                   "not counted", "modelled", "intrinsic value", "zero when out of the money"):
        assert needle in carry, f"{needle!r} is missing from the carry-rule paragraph"


def test_the_carry_rule_paragraph_left_out_two_rules_and_named_the_wrong_home():
    """Finding N2: the rules are built in `replay.py` (on base_tsla), and the nightly only runs
    them. Finding N3: two more rules of `replay.py` belong in the list, each checked against
    its docstring and `_end_of_session`."""
    carry = LOOP[LOOP.index("The degraded-session carry rule"):LOOP.index("The Apply gate (T3.6)")]
    assert ("These rules are built and labelled in `tbot.shadow_learning.rules.research.replay` "
            "(on base_tsla); the nightly runs them each evening.") in carry
    assert ("A rule's session is judged only when every lot that rule holds has a bid no older "
            "than its band's measured 90th-percentile quote age; otherwise that rule's session is "
            "not judged, and one rule's unpriced lot never changes another rule's result.") in carry
    assert ("A lot of a rule that may not stay overnight and is still open when the recording "
            "ends is closed at the last two-sided bid no older than its freshness limit, stamped "
            "at the end of the recording, labelled `modelled`; with no such bid it stays open and "
            "that rule's session is not judged.") in carry
    assert "ll/g8" not in carry


def test_the_two_added_carry_rules_are_in_replay_py():
    """Both sentences describe code that exists on this branch: the judged-rule sentence is in
    the module docstring, and the end-of-recording close is `_end_of_session`."""
    # G0 of the 5 Dec 2026 removal (R-F (2)): the rule loop's files are read lazily and the test skips when they are on the removed-names list.
    replay = read_unless_removed(ROOT, "src/tbot/shadow_learning/rules/research/replay.py")
    flat = " ".join(replay.split())
    assert "one rule's unpriced lot never changes another rule's result" in flat
    assert "bid no older than its band's own measured 90th-percentile quote age" in flat
    assert "def _end_of_session(" in replay
    assert "stamped at the end of the recording" in flat
    assert 'basis="modelled"' in replay and "DATA_END" in replay


def test_the_decision_range_in_the_entry_and_the_plan_snapshot_disagreed():
    """Finding N4: P27 and P28 are in no tracked file unless the plan snapshot holds them."""
    assert ("Its decisions are P1 to P28; P27 and P28 were raised on 17 Nov 2026 and decided the "
            "same night, at 22:51 ET (the entry after this one)") in LOOP
    assert "Its decisions are P1 to P26" not in LOOP
    assert "were raised on 17 Nov 2026 and are open" not in LOOP
    plan = _flat(PLAN)
    for row in ("| P27 | The Apply gate never opens for `long_term` with today's code: Apply takes "
                "only `long_term_stop_fraction`, `long_term_take_profit_fraction`, "
                "`long_term_target_dte`; a rule's `paper_setting` may hold only "
                "`long_term_min_dte`, `long_term_max_dte`, `long_term_max_fires_per_day` (R3b-B2 "
                "forbids exit keys). Keep, or change one list by a reviewed code change | "
                "**Open.** Raised 17 Nov 2026 from G10's review; recommended: keep |",
                "| P28 | The degraded-session carry rule of T3.1 (built and labelled, never put to "
                "him; R3b-S12 asks for a dated decision) | **Open.** Raised 17 Nov 2026 from "
                "G10's review |"):
        assert row in plan, row
    assert plan.index("| P27 |") > plan.index("**P26, alert style:**")


def test_the_carry_rule_was_said_to_be_decided_when_he_was_never_asked():
    """He agreed the judging design as a whole (P6) before round 3 returned R3b-S12, which asks
    for a dated decision of its own about this rule. The decision came at 22:51 ET on 17 Nov 2026
    as "yes to all" to a list whose row D5 put the rule. The entries must say that this is a
    READING of that answer and not his words about the rule, and must keep the old claims out."""
    assert "built and labelled, then decided on 17 Nov 2026: keep as built (D5, decision P28)" in LOOP
    assert "decision P28" in LOOP
    assert "built and labelled, NOT decided" not in LOOP
    assert "Until he decides" not in LOOP
    assert "he agreed under P6" not in LOOP
    assert "This is a stated exception" not in LOOP
    assert "He was never asked about it on its own" not in LOOP
    assert "is a reading of his \"yes to all\", not his words about this rule" in LOOP


def test_the_decision_entry_for_d4_and_d5_left_out_a_part_the_file_demands():
    """LEARNING-LOOP-D4-D5 (17 Nov 2026, 22:51 ET): his words as the chat shows them, the reading said
    plainly, what is decided, the pin, Not claimed, the rollback and the files."""
    for needle in ("22:51 ET", "\"yes to all\"",
                   "| L1 | Batch B goes live | Tomorrow night; needs \"go batch B\" and your "
                   "answers to D4 and D5 |",
                   "To move a row into a build, say yes to it.",
                   "Bad-data sessions in the learning loop (in batch B). A session with bad data "
                   "is not judged. The money result of a trade that was open in it moves into the "
                   "next good session. CLAUDE.md section 5 says degraded periods are excluded. "
                   "This design keeps the judgement out and keeps the money result. ... Keep as "
                   "built?",
                   "A reading, said plainly", "not his words about either rule",
                   "stated exception to the letter of \"Periods when the system was degraded are "
                   "excluded\"", "D5 (P28)", "D4 (P27)", "Paper only, and enforced",
                   "**Not claimed.**", "**Rollback.**", "Files:", "checked against the session transcript on 18 Nov 2026"):
        assert needle in DECISIONS, f"{needle!r} is missing from the D4/D5 entry"
    assert "That the carry rule is right" in DECISIONS


def test_a_text_said_p27_or_p28_was_open_after_he_decided_them():
    """The decision text was updated in every place that said each waited for him."""
    # D12 (25 Nov 2026): `long_term_proposal_resolution.py` was removed with the Apply and Reject routes.
    for name in ("src/tbot/config.py", "CLAUDE.md"):
        text = _flat((ROOT / name).read_text())
        assert "decision P27, open" not in text, name
        assert "(open as decision P28)" not in text, name
    for name in ("src/tbot/shadow_learning/rules/research/report.py",
                 "src/tbot/shadow_learning/rules/research/nightly.py"):
        if not (ROOT / name).exists() and removed_path(name):
            continue                                        # G0 of the 5 Dec 2026 removal (R-F (2)): a file on the removed-names list may be absent
        text = _flat((ROOT / name).read_text())
        assert "not claimed as decided" not in text, name
        assert "Decided 17 Nov 2026" in text or "decided on 17 Nov 2026" in text, name


def test_the_entry_called_a_score_the_files_own_bar():
    assert "not the repository's 70% kind-P bar (plan section 6)" in LOOP
    assert "not this file's 70% kind-P bar" not in LOOP


def test_the_entry_said_the_gate_imports_nothing_when_it_reaches_the_engine_through_a_helper():
    """The gate imports none of the rules package, `config_sync` or the order path directly. It
    does LOAD the risk layer, `tbot.broker.base`, `tbot.engine` and `tbot.paper_trading.risk`,
    through `tier_promotion` and `parameter_tuner`, for shared types; the entry says exactly that
    (finding N1). The claim itself is checked against a fresh interpreter in
    `tests/test_long_term_apply_gate.py::test_the_boundary_text_matched_what_the_module_loads`."""
    assert ("It imports nothing of the rules package, `config_sync` or the order path directly"
            in LOOP)
    assert ("Through `tier_promotion` and `parameter_tuner` it loads the risk layer, "
            "`tbot.broker.base`, `tbot.engine` and `tbot.paper_trading.risk` for shared types, as "
            "it did before the gate; it calls no order function.") in LOOP
    assert "only through `parameter_tuner`'s shared grading types" not in LOOP


def test_a_choice_label_was_quoted_as_the_operators_words_when_he_did_not_write_it():
    """He chose the option labelled "Accept all recommended". The phrase "as recommended" in
    quote marks was never his label (finding F12)."""
    assert '"as recommended"' not in LOOP
    assert '"as recommended"' not in DASHBOARD
    config_source = (ROOT / "src" / "tbot" / "config.py").read_text()
    assert 'plan "as recommended"' not in config_source
    assert "Accept all recommended" in config_source


def test_the_entry_named_a_file_that_is_not_on_this_branch():
    """Step 2 of the fix round: G8's `scripts/rule_loop.py nightly` and `approve`, its
    `docs/ops/README.md` and the `app.build` boot call all exist now. The entry no longer carries
    the "(built in ll/g8)" or "wired in the integration merge" qualifiers, and every path it names
    is a file on this branch."""
    for stale in ("ll/g8", "wired in the integration merge", "not on this branch yet",
                  "integration merge"):
        assert stale not in LOOP, f"{stale!r} is still in the LEARNING-LOOP entry"
        assert stale not in DASHBOARD, f"{stale!r} is still in the section 7 entry"
    for needle in ("`scripts/rule_loop.py nightly`", "`docs/ops/README.md`",
                   "`scripts/rule_loop.py approve <rule_id> --words \"...\"`"):
        assert needle in LOOP, f"{needle!r} is missing from the entry"
    named = set(re.findall(r"`((?:src|tests|scripts|docs)/[A-Za-z0-9_./-]+\.[a-z]+)`",
                           LOOP + " " + DASHBOARD))
    assert len(named) >= 20, named
    # D12 (25 Nov 2026): the Apply gate's files were removed on purpose with the model layer.
    missing = sorted(path for path in named if not (ROOT / path).exists() and not removed_path(path))
    assert not missing, f"the entries name files that do not exist: {missing}"
    if (ROOT / "scripts" / "rule_loop.py").exists() or not removed_path("scripts/rule_loop.py"):
        script = (ROOT / "scripts" / "rule_loop.py").read_text()
        assert "nightly" in script and "approve" in script


def test_the_boot_line_paragraph_described_a_call_that_does_not_exist():
    """The `app.build` call exists and a test holds it
    (`tests/test_the_boot_never_reported_the_rule_loop_switches.py`); the paragraph says so."""
    start = LOOP.index("Boot line.")
    boot = LOOP[start:LOOP.index("Rollback.", start)]
    assert ("At every start each switch says its value and its source (default, settings row or "
            "environment), and says when a prod profile overruled what was asked "
            "(`tbot.learning.rule_loop_boot.report_rule_loop_switches`). `app.build` calls it "
            "beside `_report_shadow_auto_promotion`, and the boot log carries one line for each "
            "switch.") in boot
    assert "not on this branch" not in boot and "will say" not in boot


def test_the_entry_tests_list_left_out_the_two_new_test_files():
    """Finding N6."""
    tests_list = LOOP[LOOP.index("Tests: "):]
    for name in ("tests/test_the_gate_was_said_to_open_once_a_rule_passed_while_no_rule_can_carry"
                 "_an_apply_key.py", "tests/test_learning_loop_claude_md_entry.py",
                 "tests/test_long_term_apply_gate.py", "tests/test_config_sync_set_notice.py",
                 "tests/test_the_boot_never_reported_the_rule_loop_switches.py"):
        assert name in tests_list, name
    assert "`tests/test_long_term_council_proposal_endpoints.py` (3 tests changed, 2 added)" in (
        tests_list)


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


def test_the_merge_put_another_entrys_correction_inside_this_one():
    """The automatic merge of G11's RUN-NOW-DAY-FIX correction put it after the LEARNING-LOOP
    bullet, where it reads as a correction of this entry and "the two entries above" points at
    the wrong two. It is an indented paragraph of the RUN-NOW-TRIGGER-PER-STRATEGY bullet and
    belongs directly after that bullet's last paragraph."""
    assert "RUN-NOW-DAY-FIX" not in LOOP
    marker = "Correction, 17 Nov 2026 (RUN-NOW-DAY-FIX)"
    assert SECTION_5.index(marker) < SECTION_5.index("- **The nightly learning loop")
    per_strategy = SECTION_5.index('- **Per-strategy "Run Council Now" buttons')
    assert per_strategy < SECTION_5.index(marker)
    between = SECTION_5[per_strategy:SECTION_5.index(marker)]
    assert "\n- **" not in between, "another bullet sits between the per-strategy entry and it"
