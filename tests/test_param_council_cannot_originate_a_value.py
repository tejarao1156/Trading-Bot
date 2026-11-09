"""The LLM council's reply schema has no field that could ever hold a number.

Mirrors the structural proof CLAUDE.md section 3 and ``tbot.risk.jev_hook``
already demand for every model-facing type: introspected via
``dataclasses.fields`` (never hand-copied from the source), and the source text
of every ``param_council*`` module is AST-free-of the literal SQL strings that
would mean this "review only" layer had started writing the trading ledger.

Extended 8 Nov 2026 (the five-question build) to walk ``ParamCouncilAnswer``'s
four new sub-answers (:class:`EvidenceAnswer`, :class:`OverfitAnswer`,
:class:`ConflictAnswer`, :class:`MagnitudeAnswer`) exactly as strictly as
question 1's own fields -- a scan that only looked at the top-level dataclass
would miss a numeric field hidden one level down inside one of these four.
"""
from __future__ import annotations

import dataclasses
import pathlib

from tbot.llm.param_council import (
    Category,
    Confidence,
    ConflictAnswer,
    ConflictCheck,
    EvidenceAnswer,
    EvidenceStrength,
    MagnitudeAnswer,
    MagnitudeCheck,
    OverfitAnswer,
    OverfitRisk,
    ParamCouncilAnswer,
    Severity,
    Verdict,
)

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "llm"
PARAM_COUNCIL_FILES = sorted(SRC.glob("param_council*.py"))

BANNED_SQL = (
    "UPDATE strategy_parameter_proposal",
    "INSERT INTO strategy_parameter_proposal",
    "UPDATE settings",
    "INSERT INTO settings",
)

NUMERIC_TYPES = (int, float, complex)

# Every sub-answer dataclass question 2 through 5 produces, each (enum, enum
# instance, closed-enum type) so this file can build and scan one of each the
# same way it scans ParamCouncilAnswer itself -- never four separate, hand-
# duplicated test bodies that could silently drift apart.
SUB_ANSWERS = (
    (EvidenceAnswer, EvidenceStrength.STRONG, (EvidenceStrength, Confidence)),
    (OverfitAnswer, OverfitRisk.LOOKS_DURABLE, (OverfitRisk, Confidence)),
    (ConflictAnswer, ConflictCheck.NO_CONFLICT_SEEN, (ConflictCheck, Confidence)),
    (MagnitudeAnswer, MagnitudeCheck.PROPORTIONATE, (MagnitudeCheck, Confidence)),
)


def test_param_council_files_exist():
    names = {p.name for p in PARAM_COUNCIL_FILES}
    assert {"param_council.py", "param_council_inputs.py", "param_council_board.py"} <= names


def test_param_council_answer_has_no_numeric_field():
    """Every TOP-LEVEL field, introspected, is an enum, a sub-answer dataclass
    or text -- never a bool/int/float. (The sub-answers' OWN fields are checked
    by :func:`test_every_sub_answer_has_no_numeric_field` below.)"""
    sample = ParamCouncilAnswer(Verdict.OBJECTS, Category.OTHER_CONCRETE_REASON,
                                Severity.MEDIUM, reason="example")
    fields = dataclasses.fields(sample)
    assert fields, "ParamCouncilAnswer has no fields at all"
    for f in fields:
        value = getattr(sample, f.name)
        # bool is an int subclass in Python, so it is checked (and refused)
        # ahead of the general numeric check, not folded into it.
        assert not isinstance(value, bool), f.name
        assert not isinstance(value, NUMERIC_TYPES), (
            f"{f.name} holds a {type(value).__name__}: a model-facing reply may "
            "never have a numeric field (CLAUDE.md section 3)")


def test_param_council_answer_every_field_is_enum_or_text():
    sample = ParamCouncilAnswer(Verdict.NO_OBJECTION, Category.NONE, Severity.NONE)
    for f in dataclasses.fields(sample):
        value = getattr(sample, f.name)
        assert isinstance(value, (Verdict, Category, Severity, str, EvidenceAnswer,
                                  OverfitAnswer, ConflictAnswer, MagnitudeAnswer)), (
            f"{f.name} is a {type(value).__name__}, not a closed enum, a sub-answer "
            "or text")


def test_every_sub_answer_has_no_numeric_field():
    """Walks ALL FOUR sub-answer dataclasses' own fields (``choice``,
    ``confidence``, ``reason``) the identical way the top-level test walks
    ``ParamCouncilAnswer``'s: nowhere in any of the five questions' replies is
    there a field a number could be written into."""
    for dataclass_cls, choice, _ in SUB_ANSWERS:
        sample = dataclass_cls(choice, Confidence.HIGH, "example")
        fields = dataclasses.fields(sample)
        assert fields, f"{dataclass_cls.__name__} has no fields at all"
        for f in fields:
            value = getattr(sample, f.name)
            assert not isinstance(value, bool), f"{dataclass_cls.__name__}.{f.name}"
            assert not isinstance(value, NUMERIC_TYPES), (
                f"{dataclass_cls.__name__}.{f.name} holds a {type(value).__name__}: "
                "a model-facing reply may never have a numeric field (CLAUDE.md "
                "section 3)")


def test_every_sub_answer_field_is_enum_or_text():
    for dataclass_cls, choice, enum_types in SUB_ANSWERS:
        sample = dataclass_cls(choice, Confidence.MEDIUM, "example")
        for f in dataclasses.fields(sample):
            value = getattr(sample, f.name)
            assert isinstance(value, (*enum_types, str)), (
                f"{dataclass_cls.__name__}.{f.name} is a {type(value).__name__}, "
                "not a closed enum or text")


def test_confidence_itself_is_a_closed_three_way_enum_never_a_number():
    """``Confidence`` is the shared "how sure" field for all four informational
    questions; it must stay a closed word, never drift into a 0-100 number or a
    float some day."""
    members = list(Confidence)
    assert {m.value for m in members} == {"LOW", "MEDIUM", "HIGH"}
    for m in members:
        assert isinstance(m.value, str)
        assert not isinstance(m.value, NUMERIC_TYPES)


def test_param_council_modules_never_write_the_trading_tables():
    offenders = []
    for path in PARAM_COUNCIL_FILES:
        text = path.read_text()
        for banned in BANNED_SQL:
            if banned in text:
                offenders.append(f"{path.name}: {banned!r}")
    assert not offenders, offenders


def test_param_council_inputs_only_selects():
    """The one module that talks to sqlite only ever SELECTs; a mutating verb
    anywhere in its source is a defect in a module documented as read-only."""
    text = (SRC / "param_council_inputs.py").read_text()
    for verb in ("UPDATE ", "INSERT ", "DELETE ", "DROP ", "ALTER ", "CREATE "):
        assert verb not in text, verb
