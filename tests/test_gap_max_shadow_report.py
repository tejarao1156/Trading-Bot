"""The day-file section 5e, the JSON key ``gap_max`` and the guarded block of the review script (7 Dec 2026). Tests first."""
from __future__ import annotations

import ast
import pathlib

from tests._gap_max_support import D7, gm, lot, path_from

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _report():
    m = gm()
    x = lot(held=path_from(("10:21", "15:45", 8.0)))
    out = m.evaluate_lot(x, {}, None)
    return m.build_report({D7: [out]}, clean_days={D7}, first_day=None, version_start=D7, targets={}, fills=[], context={})


def test_the_report_has_the_heading_the_label_and_the_json_keys():
    r = _report()
    text = "\n".join(r.lines)
    assert "Practice exit: sell at the gap's maximum (watch only)" in text
    assert "hindsight" in text.lower() and "not a fill model" in text.lower()
    assert set(r.json) >= {"version", "tag", "family", "descriptive", "judging", "rungs", "lots", "targets", "fills", "context"}
    assert r.json["version"] == gm().gm_version() and r.json["tag"] == gm().RULE_TAG


def test_the_report_says_not_judged_for_a_lot_it_could_not_read():
    text = "\n".join(_report().lines)
    assert "not judged" in text.lower()


def test_the_day_record_prints_section_5e_and_the_json_key():
    from tbot.research import rule_review_record as rec

    assert "gap_max" in rec.DayRecord.__dataclass_fields__
    r = _report()
    out = rec.render_gap_max_section(r)
    assert out[0].startswith("## 5e. ") and any("Practice exit" in x for x in out)
    assert rec.render_gap_max_section(None)[1].lower().startswith("the gap-max practice copy was not built")
    assert rec.gap_max_json(None) is None and rec.gap_max_json(r) == r.json


def test_the_script_builds_the_report_inside_its_own_guard():
    """One fault in the practice copy is one note and never a lost report: the call sits in a ``try`` that records a note."""
    src = (ROOT / "scripts" / "daily_rule_review.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    found = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Try):
            body = ast.dump(ast.Module(node.body, []))
            if "build_report" in body or "_gap_max_report" in body:
                found = True
                assert node.handlers, "the block has no handler"
    assert found, "the script never calls the practice copy inside a try"


def test_the_arms_version_is_unmoved_by_the_report():
    import tbot.research.evening_arms as ea

    _report()
    assert ea.arms_version() == "wa425bfd0d"


def test_an_unread_bar_book_is_no_change_and_never_zero_in_the_report():
    r = _report()
    row = r.json["lots"][0]
    assert row["judged"] is False and row["rungs"] is None
