"""A model's answer is read strictly, and what cannot be read is REVIEW.

Build group L1 LLM-GATE, the parse half (CLAUDE.md section 3: a parse failure is
never a trade, and a model has no field in which to express a number). Each test
is named after the mistake it prevents and was mutation-proven.
"""
from __future__ import annotations

import ast
import dataclasses
import pathlib

import pytest

from tbot.agents import schemas
from tbot.agents.schemas import (
    Conviction,
    Direction,
    DriveView,
    NewsView2,
    Subject,
    parse_drive_view,
    parse_news_view2,
    parse_panel_view,
)
from tbot.llm.client import extract_json
from tbot.llm.parse import (
    DRIVE_VIEW_KEYS,
    NEWS_VIEW2_KEYS,
    ParseOutcome,
    ParseReason,
    extract_json_object,
    strict_object,
    strip_think,
)

TESTS = pathlib.Path(__file__).resolve().parent
GOOD = '{"direction":"up","conviction":"high","subject":"tesla"}'


def _view(text: str) -> NewsView2:
    return parse_news_view2(strict_object(text, NEWS_VIEW2_KEYS).payload)


def _is_review(view: NewsView2) -> bool:
    return (view.direction is Direction.REVIEW and view.conviction is Conviction.NONE
            and view.subject is Subject.REVIEW and view.needs_review)


# ------------------------------------------------------------------- REVIEW
@pytest.mark.parametrize("text", [
    "I think Tesla goes up, but it is hard to say.",
    "", "   ", "[]", "[1, 2, 3]", "{}", "null", "42", '"up"',
    '{"direction": "up"',
    '{"direction":"up"}',                                              # two words missing
    '{"direction":"up","conviction":"high"}',                          # subject missing
    '{"direction":"sideways","conviction":"high","subject":"tesla"}',
    '{"direction":"up","conviction":"extreme","subject":"tesla"}',
    '{"direction":"up","conviction":"high","subject":"the moon"}',
    '{"direction":"review","conviction":"high","subject":"tesla"}',    # a sentinel is no answer
    '{"direction":"up","conviction":"none","subject":"tesla"}',
    '{"direction":"up","conviction":"high","subject":"review"}',
    '{"direction":5,"conviction":"high","subject":"tesla"}',
    '{"direction":null,"conviction":"high","subject":"tesla"}',
    '{"direction":["up"],"conviction":"high","subject":"tesla"}',
])
def test_an_unparseable_model_answer_became_a_neutral_view(text):
    """Never a default direction: a parse failure that reads as "unclear" or "low"
    is indistinguishable from a considered decision."""
    assert _is_review(_view(text)), text
    assert _is_review(parse_news_view2(None))


def test_a_well_formed_view_is_read_as_the_words_it_holds():
    view = _view(GOOD)
    assert (view.direction, view.conviction, view.subject) == (
        Direction.UP, Conviction.HIGH, Subject.TESLA)
    drive = parse_drive_view(strict_object('{"direction":"down","conviction":"low"}',
                                           DRIVE_VIEW_KEYS).payload)
    assert (drive.direction, drive.conviction) == (Direction.DOWN, Conviction.LOW)
    assert _is_review(_view(GOOD.replace("tesla", "third_party").replace("up", "x")))
    assert _view(GOOD.replace("tesla", "third_party")).subject is Subject.THIRD_PARTY
    assert parse_drive_view(None).needs_review
    assert parse_drive_view({"direction": "up"}).needs_review


# ----------------------------------------------------------------- the panel
@pytest.mark.parametrize("dissent", [None, 0, 1, "false", "true", "False", [], {}, 0.0])
def test_a_panel_reply_with_no_dissent_field_was_tradeable(dissent):
    """``bool(payload.get("dissent", False))`` read a missing field, null and 0 as
    "no dissent", and the string "false" as True. It must be a JSON boolean."""
    base = {"direction": "up", "conviction": "high"}
    missing = parse_panel_view(base)
    assert missing.direction is Direction.REVIEW and not missing.is_tradeable
    wrong = parse_panel_view({**base, "dissent": dissent})
    assert wrong.direction is Direction.REVIEW and not wrong.is_tradeable


def test_a_boolean_dissent_is_read_as_given():
    base = {"direction": "up", "conviction": "high"}
    assert parse_panel_view({**base, "dissent": False}).is_tradeable
    assert not parse_panel_view({**base, "dissent": True}).is_tradeable
    assert parse_panel_view({**base, "dissent": True}).dissent is True


# --------------------------------------------------- reasoning blocks and conflicts
def test_a_draft_verdict_inside_a_think_block_was_the_answer():
    draft = '{"direction":"down","conviction":"high","subject":"tesla"}'
    final = '{"direction":"up","conviction":"low","subject":"tesla"}'
    text = f"<think>my first draft: {draft}\nlet me reconsider</think>\n{final}"
    outcome = strict_object(text, NEWS_VIEW2_KEYS)
    assert outcome.payload == {"direction": "up", "conviction": "low", "subject": "tesla"}
    assert _view(text).direction is Direction.UP
    # A block that never closes holds no answer at all, and a stray closing tag
    # discards what came before it.
    assert strict_object(f"<think>{draft}", NEWS_VIEW2_KEYS).payload is None
    assert strict_object(f"reasoning {draft}</think>{final}", NEWS_VIEW2_KEYS).payload == \
        {"direction": "up", "conviction": "low", "subject": "tesla"}
    assert strip_think("a<THINK>x</THINK>b") == "ab"
    assert extract_json(f"<think>{draft}</think>{final}") == {
        "direction": "up", "conviction": "low", "subject": "tesla"}


def test_two_conflicting_verdicts_in_one_reply_were_not_review():
    up = '{"direction":"up","conviction":"high","subject":"tesla"}'
    down = '{"direction":"down","conviction":"high","subject":"tesla"}'
    outcome = strict_object(f"{up} no wait, actually {down}", NEWS_VIEW2_KEYS)
    assert outcome.payload is None and outcome.reason is ParseReason.CONFLICTING_OBJECTS
    assert _is_review(_view(f"{up}\n{down}"))
    assert extract_json(f"{up} {down}") is None
    # The same object twice is not a conflict.
    assert strict_object(f"{up}\n```\n{up}\n```", NEWS_VIEW2_KEYS).payload is not None


def test_a_duplicate_key_was_last_wins_not_review():
    text = '{"direction":"up","direction":"down","conviction":"high","subject":"tesla"}'
    outcome = strict_object(text, NEWS_VIEW2_KEYS)
    assert outcome.payload is None and outcome.reason is ParseReason.DUPLICATE_KEY
    assert _is_review(_view(text))
    nested = '{"direction":"up","why":{"a":1,"a":2},"conviction":"high","subject":"tesla"}'
    assert strict_object(nested, NEWS_VIEW2_KEYS).reason is ParseReason.DUPLICATE_KEY
    assert extract_json('{"a": 1, "a": 2}') is None


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity", "1e999", "-1e999"])
def test_nan_was_accepted_from_a_model(literal):
    text = f'{{"direction":"up","conviction":"high","subject":"tesla","weight":{literal}}}'
    outcome = strict_object(text, NEWS_VIEW2_KEYS)
    assert outcome.payload is None and outcome.reason is ParseReason.NON_FINITE
    assert extract_json(text) is None
    assert _is_review(_view(text))


# --------------------------------------------------------- look-alikes
@pytest.mark.parametrize("lookalike", [
    "\N{FULLWIDTH LATIN SMALL LETTER U}\N{FULLWIDTH LATIN SMALL LETTER P}",
    "u\N{ZERO WIDTH SPACE}p",                  # a zero-width space inside
    "\N{ZERO WIDTH SPACE}up",                  # ... in front
    "up\N{ZERO WIDTH SPACE}",                  # ... behind
    "\N{CYRILLIC SMALL LETTER U}p",            # a Cyrillic u
    "u\N{CYRILLIC SMALL LETTER ER}",           # a Cyrillic p
    "\N{LATIN LETTER SMALL CAPITAL U}p",       # a small-capital u
    "up\N{COMBINING ACUTE ACCENT}",            # a combining accent
])
def test_a_look_alike_direction_was_normalised_into_a_tradeable_one(lookalike):
    """No Unicode normalisation anywhere: a copy of "up" is not "up"."""
    text = f'{{"direction":"{lookalike}","conviction":"high","subject":"tesla"}}'
    assert _is_review(_view(text)), repr(lookalike)
    assert parse_drive_view({"direction": lookalike, "conviction": "high"}).needs_review
    assert parse_panel_view({"direction": lookalike, "conviction": "high",
                             "dissent": False}).direction is Direction.REVIEW


def test_the_plain_words_still_read_whatever_their_case():
    assert _view(GOOD.replace('"up"', '"UP"')).direction is Direction.UP
    assert _view(GOOD.replace('"up"', '" up "')).direction is Direction.UP


# --------------------------------------------------------------- dropped keys
def test_a_forbidden_field_from_a_model_was_dropped_silently():
    text = ('{"direction":"up","conviction":"high","subject":"tesla",'
            '"price":362.5,"strike":400,"qty":3,"rationale":"buy the 400C now"}')
    outcome = strict_object(text, NEWS_VIEW2_KEYS)
    assert isinstance(outcome, ParseOutcome)
    assert outcome.dropped_keys == ("price", "qty", "rationale", "strike"), \
        "every key outside the view, counted by name"
    assert outcome.payload == {"direction": "up", "conviction": "high", "subject": "tesla"}
    view = parse_news_view2(outcome.payload)
    assert (view.direction, view.conviction, view.subject) == (
        Direction.UP, Conviction.HIGH, Subject.TESLA)
    assert strict_object(GOOD, NEWS_VIEW2_KEYS).dropped_keys == ()
    assert {"direction", "conviction", "subject"} == NEWS_VIEW2_KEYS
    assert {"direction", "conviction"} == DRIVE_VIEW_KEYS


def test_the_legacy_extractor_shares_the_strict_rules_and_keeps_its_old_behaviour():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('noise {"a": {"b": 2}} more') == {"a": {"b": 2}}
    assert extract_json("[1, 2, 3]") is None and extract_json('{"a": ') is None
    assert extract_json_object("no json here") is None
    assert extract_json('```json\n{"direction":"up"}\n```') == {"direction": "up"}


# ------------------------------------------------------------ no numbers anywhere
def _schema_classes():
    return [obj for obj in vars(schemas).values()
            if dataclasses.is_dataclass(obj) and isinstance(obj, type)]


def test_a_production_view_gained_a_numeric_field():
    classes = {c.__name__: c for c in _schema_classes()}
    assert {"NewsView", "PanelView", "NewsView2", "DriveView"} <= set(classes)
    for cls in classes.values():
        for f in dataclasses.fields(cls):
            annotation = f.type if isinstance(f.type, str) else f.type.__name__
            assert annotation not in ("int", "float", "complex", "Decimal"), \
                f"{cls.__name__}.{f.name} is numeric"
    assert [f.name for f in dataclasses.fields(NewsView2)] == [
        "direction", "conviction", "subject"]
    assert [f.name for f in dataclasses.fields(DriveView)] == ["direction", "conviction"]
    for banned in ("rationale", "raw", "event_class"):
        assert banned not in {f.name for f in dataclasses.fields(NewsView2)}
        assert banned not in {f.name for f in dataclasses.fields(DriveView)}
    # ParseOutcome holds a tuple of key names and lives in the parser, not here, so the
    # module-wide no-number test never has to see it.
    assert "ParseOutcome" not in vars(schemas)


def test_the_no_number_test_was_loosened_to_admit_a_new_type():
    """``tests/test_agents.py`` allows a set of annotations. It was widened once, to a
    closed enum, and the set is pinned here by equality so that nobody widens it
    again to ``int`` or ``float`` to make a red test green."""
    tree = ast.parse((TESTS / "test_agents.py").read_text())
    allowed = None
    for func in ast.walk(tree):
        if (isinstance(func, ast.FunctionDef)
                and func.name == "test_no_schema_field_can_hold_a_number_at_all"):
            for node in ast.walk(func):
                if (isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") ==
                        "allowed"):
                    allowed = ast.literal_eval(node.value)
    assert allowed == {"str", "bool", "Direction", "Conviction", "Subject"}
    used = set()
    for cls in _schema_classes():
        for f in dataclasses.fields(cls):
            used.add(f.type if isinstance(f.type, str) else f.type.__name__)
    assert used == allowed, "an annotation the schema uses that the test does not allow"


def test_the_schema_module_calls_no_number_function():
    source = pathlib.Path(schemas.__file__).read_text()
    called = {n.func.id for n in ast.walk(ast.parse(source))
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not (called & {"int", "float", "complex", "Decimal", "eval", "literal_eval"})
