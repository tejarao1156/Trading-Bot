"""RULES-7 (gap hunt, 20 Nov 2026): the review's deny list must hold every key a prod profile pins,
floors or caps, not only ``PROD_PINNED`` and ``PROD_CEILINGS``.

SHADOW-DAILY-TUNING (CLAUDE.md section 5) says the deny list "names every prod-pinned and prod-ceiling
key (a test fails if the two lists meet)". The code unioned two dicts, and 25 keys of the other pin
and floor dicts were missing (``chart_gate_*``, ``held_read_mode``, ``manual_close_fast_lane``,
``paper_loss_halts_enabled``, ``rule_loop_enabled`` and more)."""
from __future__ import annotations

import ast
from pathlib import Path

import tbot.config as config
from tbot.research import eod_review as er

CONFIG_SOURCE = Path(config.__file__).read_text()


def _pin_dict_names_in_the_source() -> set[str]:
    """Every module-level name in ``config.py`` that holds a prod pin, floor or ceiling, read from the
    source, so a dict this test and the code both forgot cannot hide."""
    names: set[str] = set()
    for node in ast.parse(CONFIG_SOURCE).body:
        targets = []
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
        elif isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        for name in targets:
            if name.endswith("_PINNED") or name in {"PROD_CEILINGS", "PROD_FLOORS", "DRIVE_PROD_FLOORS"}:
                names.add(name)
    return names


def test_the_deny_list_missed_a_pinned_key():
    names = _pin_dict_names_in_the_source()
    assert {"PROD_PINNED", "PROD_CEILINGS", "PROD_FLOORS", "DRIVE_PROD_FLOORS", "CHART_GATE_PINNED",
            "HELD_READ_PINNED", "MANUAL_CLOSE_FAST_LANE_PINNED", "PAPER_LOSS_HALTS_PINNED",
            "RULE_LOOP_PINNED"} <= names
    deny = er.deny_list()
    missed: dict[str, list[str]] = {}
    for name in sorted(names):
        table = getattr(config, name)
        assert isinstance(table, dict), name
        absent = sorted(k for k in table if k not in deny and k not in er.PINNED_KEYS_THE_REVIEW_MAY_TUNE)
        if absent:
            missed[name] = absent
    assert not missed, f"pinned, floored or capped keys the deny list does not name: {missed}"


def test_the_pin_discovery_in_the_code_found_every_dict_the_source_names():
    assert er.pin_table_names() >= _pin_dict_names_in_the_source()


def test_the_review_deny_list_still_holds_the_keys_of_the_25_missed_ones():
    # D12 (25 Nov 2026): `run_now_trigger_enabled` left the list with its pin when the trigger was removed; the
    # key is a retired name that nothing reads.
    deny = er.deny_list()
    for key in ("chart_gate_mode", "chart_gate_enabled", "drive_refire_directional", "held_read_mode",
                "manual_close_fast_lane", "manual_close_enabled", "paper_loss_halts_enabled",
                "paper_friction_budget_enabled", "rule_loop_enabled", "rule_promotion_gate_enabled",
                "shadow_auto_promotion_enabled", "signal_desk_shadow_bar_enabled",
                "opening_drive_earn_back_override", "macd_rsi_watch_enabled", "exit_first_concession_ticks",
                "exit_retry_max_in_cycle", "macd_rsi_indicator_exit_enabled",
                "drive_refire_min_gap_min", "signal_desk_refire_min_gap_min"):
        assert key in deny, key
        assert er.is_denied(key), key


def test_the_two_allow_listed_pinned_keys_are_the_only_exemption_and_say_why():
    """The allow-list holds ONE key a prod profile also floors: the drive's trigger (a prod FLOOR). It is paper-free;
    the pin acts on prod. ``macd_rsi_enabled`` was the second until 21 Nov 2026 (the review never switches a strategy
    off, so no `_enabled` key is on the allow-list). The key is named, with its reason, never silently dropped from the
    deny list."""
    allow, deny = er.shadow_allow_list(), er.deny_list()
    assert not (allow & deny)
    pinned = set()
    for name in _pin_dict_names_in_the_source():
        pinned |= set(getattr(config, name))
    assert allow & pinned == set(er.PINNED_KEYS_THE_REVIEW_MAY_TUNE), (
        "a new overlap between the allow-list and a pin needs a decision and a reason, not a silent pass")
    for key, reason in er.PINNED_KEYS_THE_REVIEW_MAY_TUNE.items():
        assert key in allow and key not in deny
        assert len(reason) > 40, key


def test_the_deny_list_sentence_named_a_pin_dict_the_code_does_not_find():
    """The CLAUDE.md sentence says which pin dicts the review finds: every module-level dict whose name ends in
    ``_PINNED``, plus ``PROD_CEILINGS``, ``PROD_FLOORS`` and ``DRIVE_PROD_FLOORS``, and nothing else. A pin dict with
    another name would be missed by the code AND by the test above (both use this naming rule), so the rule is pinned
    here exactly and a dict outside it is named as not found (review finding V5)."""
    named = {name for name, value in vars(config).items() if isinstance(value, dict) and name.endswith("_PINNED")}
    assert er.pin_table_names() == frozenset(named | {"PROD_CEILINGS", "PROD_FLOORS", "DRIVE_PROD_FLOORS"})
    assert "PROD_HELD_WATCH" not in er.pin_table_names(), "its keys (mode_ceiling ...) are not setting names"
    assert len(named) >= 15, "the premise: the config module has its *_PINNED dicts"
    doc = er.pin_table_names.__doc__ or ""
    assert "another name" in doc and "not found" in doc, "the docstring must say what the rule cannot find"
