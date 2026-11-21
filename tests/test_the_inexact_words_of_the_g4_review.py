"""L8 of the G4 review (20 Nov 2026), named after the mistakes: four sentences right in substance and
inexact in one word.

* "from 20:00 Eastern the UTC date is already tomorrow": in winter (EST, UTC-5) it is from 19:00;
  20:00 is the summer (EDT) figure.
* "Only ``long_term_enabled`` false is the off switch": true among the four rollback rows;
  ``long_term_mode`` not ``act`` (the tier switch) also stops new entries.
* LEARN-1's ``lessons``: every resolved lesson of the path, provisional marks of open positions and
  lessons of other venue tiers included, so "used" is ``lots``, never ``lessons - impaired``.
* LEARN-4's ``manual``: the cause of a decision several lots closed is its last lot's, so ``manual``
  is a lower bound for those.
"""
from __future__ import annotations

import inspect
import pathlib

from tbot import config as config_module
from tbot.learning import calibration
from tbot.learning import tier_promotion as tp
from tbot.learning.loop import LearningLoop
from tbot.llm import daily_review_inputs

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"


def _flat(text: str) -> str:
    return " ".join(text.replace("#", " ").split())


def test_the_utc_date_is_tomorrow_from_19_in_winter_not_20():
    for source in (inspect.getsource(tp), inspect.getsource(daily_review_inputs)):
        flat = _flat(source)
        assert "from 20:00 Eastern" not in flat, "the summer figure is called the Eastern one"
    assert "19:00 EST" in _flat(inspect.getsource(tp.compute_eligibility))
    assert "19:00 EST" in _flat(inspect.getsource(daily_review_inputs.ReviewInputsDoor._session_rows))


def test_only_long_term_enabled_false_is_the_off_switch_among_the_four_rows():
    source = _flat((SRC / "config.py").read_text(encoding="utf-8"))
    for marker in ("**Only ``long_term_enabled`` false is the off switch**",
                   "**Only `long_term_enabled` false is the off switch**"):
        assert marker not in source, "the sentence is unqualified"
    assert source.count("Of the four rows") >= 2, "both places must say 'of the four rows'"
    assert "long_term_mode" in _flat(inspect.getsource(config_module)).split("Of the four rows")[1][:900]


def test_lessons_is_not_the_used_count():
    doc = _flat(inspect.getdoc(calibration.annotate_dropped))
    assert "provisional" in doc and "other venue tiers" in doc
    assert "never ``lessons - impaired``" in doc or "never lessons - impaired" in doc
    assert "``lots``" in doc


def test_manual_is_a_lower_bound_for_a_decision_closed_by_several_lots():
    for obj in (calibration._manual_counts, LearningLoop.exit_reasons):
        doc = _flat(inspect.getdoc(obj))
        assert "several lots" in doc and "lower bound" in doc, doc
