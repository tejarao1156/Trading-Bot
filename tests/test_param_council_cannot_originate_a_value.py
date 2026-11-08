"""The LLM council's reply schema has no field that could ever hold a number.

Mirrors the structural proof CLAUDE.md section 3 and ``tbot.risk.jev_hook``
already demand for every model-facing type: introspected via
``dataclasses.fields`` (never hand-copied from the source), and the source text
of every ``param_council*`` module is AST-free-of the literal SQL strings that
would mean this "review only" layer had started writing the trading ledger.
"""
from __future__ import annotations

import dataclasses
import pathlib

from tbot.llm.param_council import Category, ParamCouncilAnswer, Severity, Verdict

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "llm"
PARAM_COUNCIL_FILES = sorted(SRC.glob("param_council*.py"))

BANNED_SQL = (
    "UPDATE strategy_parameter_proposal",
    "INSERT INTO strategy_parameter_proposal",
    "UPDATE settings",
    "INSERT INTO settings",
)

NUMERIC_TYPES = (int, float, complex)


def test_param_council_files_exist():
    names = {p.name for p in PARAM_COUNCIL_FILES}
    assert {"param_council.py", "param_council_inputs.py", "param_council_board.py"} <= names


def test_param_council_answer_has_no_numeric_field():
    """Every field, introspected, is an enum or text -- never a bool/int/float."""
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
        assert isinstance(value, (Verdict, Category, Severity, str)), (
            f"{f.name} is a {type(value).__name__}, not a closed enum or text")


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
