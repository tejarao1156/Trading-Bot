"""DESK-SHADOW-BAR (item 19, 18 Nov 2026): the what-if recorder cannot reach an order.

Structural, in the pattern of ``tests/test_parameter_tuner_cannot_reach_the_live_desk.py``:
read from the parse tree, not from a docstring. The what-if is a plain record. It is not an
``OrderIntent``, it has no leg, side or quantity, the desk's return value is built without it,
the recorder and the boot report import no broker, and the engine does not import the recorder.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
FORBIDDEN_NAMES = {"OrderIntent", "Leg", "Side", "submit", "broker", "Broker"}
RECORDER_DEFS = {"desk_shadow_bar", "stage_desk_shadow", "record_desk_shadow",
                 "DeskShadowRow", "DeskShadowBatch", "DeskShadowStats"}


def _tree(rel: str) -> ast.Module:
    return ast.parse((SRC / rel).read_text())


def _defs(tree: ast.Module, names: set[str]) -> list[ast.AST]:
    return [n for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names]


def _referenced(node: ast.AST) -> set[str]:
    out: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
        elif isinstance(n, ast.alias):
            out.add(n.name.split(".")[-1])
    return out


def _imports(path: pathlib.Path) -> set[str]:
    out: set[str] = set()
    for n in ast.walk(ast.parse(path.read_text())):
        if isinstance(n, ast.Import):
            out.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            out.add(n.module)
    return out


def test_the_shadow_recorder_reached_a_broker():
    """The new recorder code names no order type, no leg, no side, no broker and no submit."""
    tree = _tree("learning/shadow.py")
    defs = _defs(tree, RECORDER_DEFS)
    assert {d.name for d in defs} == RECORDER_DEFS, "the recorder's definitions moved"
    for d in defs:
        assert not (_referenced(d) & FORBIDDEN_NAMES), (d.name, _referenced(d) & FORBIDDEN_NAMES)


def test_the_boot_report_and_the_recorder_import_no_order_path():
    for rel in ("learning/desk_shadow_bar_boot.py",):
        imports = _imports(SRC / rel)
        assert not [m for m in imports if m.startswith(("tbot.broker", "tbot.engine",
                                                         "tbot.risk.order"))], (rel, imports)
    assert not [m for m in _imports(SRC / "learning" / "shadow.py")
                if m.startswith("tbot.broker")]


def test_the_engine_does_not_import_the_recorder():
    """`engine.py` never imports the learning loop's recorder, so a staged what-if cannot be
    reached from the order path."""
    for path in (SRC / "engine.py", *(SRC / "risk").glob("*.py"),
                 *(SRC / "paper_trading" / "risk").glob("*.py")):
        assert "tbot.learning.shadow" not in _imports(path), path


def test_the_staged_what_if_is_not_an_order_intent():
    tree = _tree("shadow_learning/compute/signal_desk.py")
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        assert cls.name in {"DeskShadowView", "DeskShadowFault", "DeskSilence", "DeskFate"}, cls.name
        assert not [b for b in cls.bases], "the staged record subclasses something"
        fields = {s.target.id for s in cls.body if isinstance(s, ast.AnnAssign)}
        assert not (fields & {"legs", "side", "quantity", "limit_price_for_order", "meta"}), fields


def test_the_what_if_branch_never_touches_the_desks_intent_list():
    """The branch is a function of its own that is not handed the `intents` list, and the desk
    still returns exactly `intents, note`."""
    tree = _tree("shadow_learning/compute/signal_desk.py")
    branch = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                  and n.name == "_stage_shadow_view")
    assert "intents" not in {a.arg for a in branch.args.args + branch.args.kwonlyargs}
    assert "intents" not in {n.id for n in ast.walk(branch) if isinstance(n, ast.Name)}
    desk = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                and n.name == "propose_signal_desk")
    returns = sorted(ast.unparse(r.value).strip("()") for r in ast.walk(desk)
                     if isinstance(r, ast.Return))
    assert returns == ["[], None", "intents, note"], returns
    appended = [ast.unparse(n.func.value) for n in ast.walk(desk)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "append"]
    assert "shadow_out" not in appended, "the desk appends to shadow_out outside the branch"
    # `_stage_shadow_view` is called only from the not-cleared arm.
    calls = [n for n in ast.walk(desk) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "_stage_shadow_view"]
    assert len(calls) == 1


def test_the_proposer_wrapped_the_staging_in_its_own_guard():
    """In `_make_proposer` the stage call sits inside a try whose handler logs and does not
    re-raise, so a fault there cannot cost the cycle."""
    tree = _tree("app.py")
    maker = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name == "_make_proposer")
    calls = [n for n in ast.walk(maker) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute) and n.func.attr == "stage_desk_shadow"]
    assert len(calls) == 1
    guarded = False
    for t in (n for n in ast.walk(maker) if isinstance(n, ast.Try)):
        if any(c in ast.walk(ast.Module(body=t.body, type_ignores=[])) for c in calls):
            assert t.handlers and not any(isinstance(x, ast.Raise)
                                          for h in t.handlers for x in ast.walk(h))
            guarded = True
    assert guarded, "stage_desk_shadow is called outside a try/except"


def test_the_silence_record_is_a_plain_reason_and_never_touches_the_intent_list():
    """S-C7 (21 Nov 2026): ``DeskSilence`` names a signal, a reason code and a sentence and nothing a trade needs; the
    helpers that build and stage it are functions of their own that are not handed ``intents`` and name no order type."""
    tree = _tree("shadow_learning/compute/signal_desk.py")
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "DeskSilence")
    fields = {s.target.id for s in cls.body if isinstance(s, ast.AnnAssign)}
    assert fields == {"tag", "silence_code", "silence_text"}, fields
    for name in ("_silence_entry", "_stage_silence"):
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
        assert "intents" not in {a.arg for a in fn.args.args + fn.args.kwonlyargs}
        assert "intents" not in {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
        assert not (_referenced(fn) & FORBIDDEN_NAMES), (name, _referenced(fn) & FORBIDDEN_NAMES)
