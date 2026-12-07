"""``build()``'s ``long_term`` wiring is pinned (X23 of ``docs/PLAN-2026-12-05-REMOVE-UNWANTED.md``; built in G0 of the removal, run in every group).

The differential test wires its own engine and proposer, so it cannot see ``build()``. These tests read ``build()``'s syntax tree (a) and the
built app (b). The mistakes they guard: a keyword of ``Engine(...)`` or ``_make_proposer(...)`` that a group deleted by mistake on a line next to
a line it was meant to delete (a lost ``known_order_key=`` books a fill found again at the venue after a restart under a second key, a second
position; a lost ``position_snapshot_conn=`` stops the ``position_price_snapshot`` rows that INV-01, the evening table and the take-profit shadow
read; a lost ``long_term_log=`` is no ``long_term`` intent at all; a lost ``bar_stage=`` is no direction and so no buy, with no error), a seed call
moved into a block that swallows errors, a lost ``_note_long_term`` call, a lost ``record_forward_cycle`` call.

The form is **base - cuts <= keywords <= base**: it passes at G0, where the cuts are still there, and on the rollback tree. The cuts are named in
``tests/_build_wiring_support.py`` and a group may not add a name to them. Each check below is shown able to fail by a planted defect in the source
text (the mutants), so a check that passes on anything fails its own test.
"""
from __future__ import annotations

import pytest

from tests import _build_wiring_support as w


@pytest.fixture(scope="module")
def source() -> str:
    return w.APP.read_text()


# ------------------------------------------------------------------------------------------------ (a) the syntax tree
def test_build_wires_long_term_as_the_base_does(source):
    """The real ``app.py``: no problem. This is the test that fails when a group loses a link of ``long_term``'s wiring."""
    assert w.source_problems(source) == []


def test_the_cuts_are_the_ones_the_plan_names_and_no_drive_keyword_is_in_the_base():
    """A group may not add a name to the cuts. The engine's cuts are the MACD/RSI exit hooks (G8) and the exit-arm arguments (G6); the
    proposer's are ``desk_fires`` (G7) and ``macd_rsi`` (G8). The base holds no drive keyword for the engine."""
    assert {"macd_rsi_exit", "macd_rsi_take_profit", "exit_arms_enabled", "exit_shadow_conn"} == w.ENGINE_CUTS
    assert {"desk_fires", "macd_rsi"} == w.PROPOSER_CUTS
    assert not [k for k in w.ENGINE_BASE if "drive" in k], "build()'s Engine(...) call holds no drive keyword at 34d2eecf"
    assert len(w.ENGINE_BASE) == 28 and len(w.PROPOSER_BASE) == 6
    assert w.ENGINE_CUTS <= w.ENGINE_BASE and w.PROPOSER_CUTS <= w.PROPOSER_BASE
    assert {"known_order_key", "position_snapshot_conn", "fetch_bars", "exit_requote"} <= w.ENGINE_BASE - w.ENGINE_CUTS


def _without_keyword(source: str, call: str, key: str) -> str:
    """The source with one keyword of one call of ``build()`` taken out, by its syntax node (never by text)."""
    import ast

    tree = ast.parse(source)
    build = w._function(tree, "build")
    target = w._calls(build, call)[0]
    target.keywords = [k for k in target.keywords if k.arg != key]
    return ast.unparse(tree)


def _with_keyword(source: str, call: str, key: str, value: str = "None") -> str:
    import ast

    tree = ast.parse(source)
    build = w._function(tree, "build")
    target = w._calls(build, call)[0]
    target.keywords.append(ast.keyword(arg=key, value=ast.parse(value, mode="eval").body))
    return ast.unparse(tree)


@pytest.mark.parametrize("key", sorted(w.ENGINE_BASE - w.ENGINE_CUTS))
def test_a_lost_engine_keyword_outside_the_cuts_failed_the_pin(source, key):
    """Every one of the 24 engine keywords that no group cuts: take it out and the pin names it. (Round 9 found two of these on lines
    next to lines a group cuts: ``known_order_key`` and ``position_snapshot_conn``.)"""
    problems = w.source_problems(_without_keyword(source, "Engine", key))
    assert any(f"lost keyword(s) ['{key}']" in p for p in problems), (key, problems)


@pytest.mark.parametrize("key", sorted(w.PROPOSER_BASE - w.PROPOSER_CUTS))
def test_a_lost_proposer_keyword_outside_the_cuts_failed_the_pin(source, key):
    problems = w.source_problems(_without_keyword(source, "_make_proposer", key))
    assert any(f"lost keyword(s) ['{key}']" in p for p in problems), (key, problems)


@pytest.mark.parametrize("key", sorted(w.ENGINE_CUTS))
def test_a_cut_engine_keyword_may_go_and_the_pin_still_passes(source, key):
    """The form is base - cuts <= keywords: a group that does cut one of its named keywords is not stopped (G6 and G8 do)."""
    assert w.source_problems(_without_keyword(source, "Engine", key)) == [], key


@pytest.mark.parametrize("key", sorted(w.PROPOSER_CUTS))
def test_a_cut_proposer_keyword_may_go_and_the_pin_still_passes(source, key):
    assert w.source_problems(_without_keyword(source, "_make_proposer", key)) == [], key


def test_a_keyword_nobody_listed_failed_the_pin(source):
    """keywords <= base: a NEW keyword is caught too, so a keyword that nobody listed cannot be lost unseen later."""
    assert any("gained keyword(s) ['drive_log']" in p for p in w.source_problems(_with_keyword(source, "_make_proposer", "drive_log")))
    assert any("gained keyword(s) ['drive_gate']" in p for p in w.source_problems(_with_keyword(source, "Engine", "drive_gate")))


def _edited(source: str, old: str, new: str) -> str:
    assert source.count(old) == 1, (old, source.count(old))
    return source.replace(old, new)


def _with_value(source: str, call: str, key: str, value: str) -> str:
    import ast

    tree = ast.parse(source)
    target = w._calls(w._function(tree, "build"), call)[0]
    for k in target.keywords:
        if k.arg == key:
            k.value = ast.parse(value, mode="eval").body
    return ast.unparse(tree)


def test_a_proposer_keyword_that_was_given_another_value_failed_the_pin(source):
    for call, key, value in (("_make_proposer", "long_term_log", "LongTermLog(path=None)"), ("_make_proposer", "bar_stage", "None"),
                             ("_make_proposer", "exit_rules", "ExitRules()"), ("Engine", "exit_rules", "ExitRules()")):
        assert w.source_problems(_with_value(source, call, key, value)), (call, key)


def test_application_lost_its_bar_stage(source):
    """A lost ``bar_stage=`` on ``Application(...)`` (it defaults to ``None``) gives no direction, so no buy ever again, with no error."""
    import ast

    tree = ast.parse(source)
    app = w._calls(w._function(tree, "build"), "Application")[0]
    app.keywords = [k for k in app.keywords if k.arg != "bar_stage"]
    assert any("Application(...) does not get bar_stage" in p for p in w.source_problems(ast.unparse(tree)))


def test_the_long_term_seed_from_the_ledger_was_dropped(source):
    mutated = _edited(source, "        long_term_log_obj.seed_from_ledger(conn, strategy=LONG_TERM)\n", "        pass\n")
    assert any("seed_from_ledger" in p for p in w.source_problems(mutated))


def test_the_exit_requote_expression_changed(source):
    """``exit_requote=`` keeps its argument expression of 34d2eecf (pinned as text): a lost one prices the in-cycle retry of a sale off the
    cycle's book."""
    old = 'webull_chain_builder if int(config["exit_retry_max_in_cycle"]) > 0 else None,'
    assert any("exit_requote" in p for p in w.source_problems(_edited(source, old, "webull_chain_builder,")))


@pytest.mark.parametrize("name", w.SEEDS)
def test_a_restart_seed_was_lost_moved_or_hidden_in_a_block(source, name):
    """The four restart seeds (today's spend, R7 friction, the profit cool-off, the stop sales) are top-level statements of ``build()``, after
    ``Engine(...)`` and before ``dashboard.portfolio = engine.portfolio``. The old pin checked only that a name was somewhere in ``app.py``."""
    import ast

    def mutate(how: str) -> str:
        tree = ast.parse(source)
        build = w._function(tree, "build")
        index = next(i for i, s in enumerate(build.body) if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call)
                     and ast.unparse(s.value.func) == name)
        stmt = build.body[index]
        if how == "dropped":
            del build.body[index]
        elif how == "in a try":
            build.body[index] = ast.Try(body=[stmt], handlers=[ast.ExceptHandler(type=None, name=None, body=[ast.Pass()])],
                                        orelse=[], finalbody=[])
        elif how == "after the portfolio line":
            del build.body[index]
            at = next(i for i, s in enumerate(build.body) if ast.unparse(s) == w.PORTFOLIO_LINE)
            build.body.insert(at + 1, stmt)
        elif how == "before the engine":
            del build.body[index]
            at = next(i for i, s in enumerate(build.body) if isinstance(s, ast.Assign) and ast.unparse(s.targets[0]) == "engine")
            build.body.insert(at, stmt)
        ast.fix_missing_locations(tree)
        return ast.unparse(tree)

    for how in ("dropped", "in a try", "after the portfolio line", "before the engine"):
        problems = w.source_problems(mutate(how))
        assert any(name in p for p in problems), (how, problems)


def test_on_order_lost_the_long_term_note(source):
    mutated = _edited(source, "        _note_long_term(long_term_log_obj, order)\n", "")
    assert any("_note_long_term" in p for p in w.source_problems(mutated))


def test_the_portfolio_line_was_lost(source):
    mutated = _edited(source, "    dashboard.portfolio = engine.portfolio\n", "")
    assert any("dashboard.portfolio = engine.portfolio" in p for p in w.source_problems(mutated))


def test_the_shadow_loop_lost_its_record_call(source):
    """A lost ``record_forward_cycle`` call stops ``long_term``'s what-if record with no warning: its Sources line has no cadence and never turns
    red."""
    mutated = _edited(source, "written = shadow_loop.record_forward_cycle(", "written = (lambda *a, **k: 0)(")
    assert any("record_forward_cycle" in p for p in w.source_problems(mutated))


# ------------------------------------------------------------------------------------------------ the F2 entry gate (added 7 Dec 2026)
# G-W's gate (6 Dec 2026) is a new link in long_term's buy path: with the shipped switch ``multi_tf`` and no gate object, EVERY buy is refused
# (``inputs_not_wired``), with no error; the suite runs at ``legacy_1m`` (tests/conftest.py), so no older test would see it. The review of G1
# (7 Dec 2026, F2) found the pin did not know the gate's keyword.
def test_the_real_source_holds_the_f2_gate_links(source):
    assert "long_term_entry_gate" in source and w.source_problems(source) == []


def test_the_proposer_lost_its_f2_gate_keyword(source):
    problems = w.source_problems(_without_keyword(source, "_make_proposer", "long_term_gate"))
    assert any("lost long_term_gate=lt_gate" in p for p in problems), problems


def test_the_proposer_was_given_another_f2_gate_object(source):
    assert any("must be 'lt_gate'" in p for p in w.source_problems(_with_value(source, "_make_proposer", "long_term_gate", "None")))


def test_application_lost_its_f2_gate(source):
    import ast

    tree = ast.parse(source)
    app = w._calls(w._function(tree, "build"), "Application")[0]
    app.keywords = [k for k in app.keywords if k.arg != "long_term_gate"]
    assert any("Application(...) does not get long_term_gate=lt_gate" in p for p in w.source_problems(ast.unparse(tree)))


def test_the_f2_gate_object_was_never_built(source):
    import ast

    tree = ast.parse(source)
    build = w._function(tree, "build")
    build.body = [n for n in build.body if not (isinstance(n, ast.Assign) and [ast.unparse(t) for t in n.targets] == ["lt_gate"])]
    assert any("must assign lt_gate" in p for p in w.source_problems(ast.unparse(tree)))


@pytest.mark.parametrize("needle", ["PriorSessionLoader(bar_stage.recorder", "not read_only", "config.get('long_term_enabled') is True"])
def test_the_f2_gate_object_lost_a_piece_of_its_assignment(source, needle):
    import ast

    tree = ast.parse(source)
    build = w._function(tree, "build")
    node = next(n for n in build.body if isinstance(n, ast.Assign) and [ast.unparse(t) for t in n.targets] == ["lt_gate"])
    # a needle that holds an open parenthesis keeps the text valid when only its argument goes (``PriorSessionLoader(None``)
    replacement = needle.replace("bar_stage.recorder", "None") if needle.startswith("PriorSessionLoader(") else "None"
    node.value = ast.parse(ast.unparse(node.value).replace(needle, replacement), mode="eval").body
    assert any(needle in p for p in w.source_problems(ast.unparse(tree))), needle


def test_the_pre_tick_step_never_prepared_the_f2_gate(source):
    mutated = _edited(source, "        self._prepare_long_term_gate(at)\n", "")
    assert any("_prepare_long_term_gate(...) exactly once" in p for p in w.source_problems(mutated))


def test_the_prepare_step_never_called_the_gate(source):
    mutated = _edited(source, "                gate.prepare(at)\n", "                pass\n")
    assert any("does not call gate.prepare" in p for p in w.source_problems(mutated))


def test_the_intent_builder_never_asked_the_f2_gate(source):
    import ast

    tree = ast.parse(source)
    fn = w._function(tree, "_long_term_intents")
    call = next(c for c in ast.walk(fn) if isinstance(c, ast.Call) and ast.unparse(c.func) == "entry_gate_verdict")
    call.args[1] = ast.Constant(None)
    assert any("not handed long_term_gate" in p for p in w.source_problems(ast.unparse(tree)))


def test_the_proposer_did_not_hand_the_f2_gate_on(source):
    import ast

    tree = ast.parse(source)
    fn = w._function(tree, "_make_proposer")
    for c in ast.walk(fn):
        if isinstance(c, ast.Call) and ast.unparse(c.func) == "_long_term_intents":
            c.keywords = [k for k in c.keywords if k.arg != "long_term_gate"]
    assert any("does not hand long_term_gate on" in p for p in w.source_problems(ast.unparse(tree)))


def test_a_tree_without_the_f2_gate_still_passes_the_pin():
    """The rollback of G-W: the source never names the gate module, so the pin asks for none of its links (and a source that names it is asked for all)."""
    assert w.f2_gate_problems("x = 1\n", None, None, {}, []) == []
    import ast

    assert w.f2_gate_problems("from x import long_term_entry_gate\n", ast.parse("def build(): pass"), ast.parse("def build(): pass").body[0], {}, [])


def test_a_new_proposer_keyword_besides_the_gate_still_failed_the_pin(source):
    assert any("gained keyword(s) ['drive_log']" in p for p in w.source_problems(_with_keyword(source, "_make_proposer", "drive_log")))


def test_the_proposers_gate_cell_was_another_object(tmp_path):
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", "TBOT_LONG_TERM_ENABLED": "true"})
    try:
        assert app.long_term_gate is not None, "long_term is on and the build is not read-only: the F2 gate object must exist"
        assert w.built_app_problems(app) == []
        kept = app.long_term_gate
        app.long_term_gate = None
        assert any("app.long_term_gate is None" in p for p in w.built_app_problems(app))
        app.long_term_gate = object()
        assert any("long_term_gate cell is not app.long_term_gate" in p for p in w.built_app_problems(app))
        app.long_term_gate = kept
    finally:
        app.close()


def test_a_source_with_no_build_failed_the_pin():
    assert w.source_problems("x = 1\n") == ["app.py holds no function build()"]


# --------------------------------------------------------------------------------------------- (b) the boot check
def test_a_built_app_passes_the_boot_check(tmp_path):
    """The boot check of every group, on a built app: the hooks are set, ``exit_requote`` is ``None`` (no Webull chain builder here: no ``.env``,
    no credentials), ``position_snapshot_conn`` is the ledger connection, ``dashboard.portfolio`` is ``engine.portfolio``, and the proposer's
    ``bar_stage`` and ``long_term_log`` cells are the app's bar stage and the one ``LongTermLog`` that the engine's hook and ``_on_order`` use."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", "TBOT_LONG_TERM_ENABLED": "true"})
    try:
        assert w.built_app_problems(app) == []
        assert app.engine.exit_requote is None
    finally:
        app.close()


def test_the_boot_check_fails_on_each_lost_link(tmp_path):
    """Each defect put on the built app: the boot check names it (so a check that passes on anything fails here)."""
    from tbot.app import build
    from tbot.paper_trading.storage.long_term_log import LongTermLog

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", "TBOT_LONG_TERM_ENABLED": "true"})
    try:
        engine = app.engine
        for hook in ("long_term_lot", "long_term_trades_today_fn", "refresh_promoted_strategies", "known_order_key"):
            kept = getattr(engine, hook)
            setattr(engine, hook, None)
            assert any(f"engine.{hook} is not set" in p for p in w.built_app_problems(app)), hook
            setattr(engine, hook, kept)
        engine.exit_requote = lambda occ: None
        assert any("exit_requote" in p for p in w.built_app_problems(app))
        engine.exit_requote = None
        conn = engine.position_snapshot_conn
        engine.position_snapshot_conn = None
        assert any("position_snapshot_conn" in p for p in w.built_app_problems(app))
        engine.position_snapshot_conn = conn
        portfolio = app.dashboard.portfolio
        app.dashboard.portfolio = None
        assert any("dashboard.portfolio" in p for p in w.built_app_problems(app))
        app.dashboard.portfolio = portfolio
        stage = app.bar_stage
        app.bar_stage = object()
        assert any("bar_stage cell" in p for p in w.built_app_problems(app))
        app.bar_stage = stage
        app.config["long_term_enabled"] = False
        assert w.built_app_problems(app) == ["the app was not built with long_term_enabled true: the check says nothing"]
        app.config["long_term_enabled"] = True
        assert w.built_app_problems(app) == []
        # a second LongTermLog on the hook: the proposer, the hook and _on_order no longer share one object
        original = engine.long_term_lot
        other = LongTermLog(path=None)
        engine.long_term_lot = lambda pos: other.lot_side(pos) is not None
        assert any("share one LongTermLog" in p for p in w.built_app_problems(app))
        engine.long_term_lot = original
    finally:
        app.close()


# ------------------------------------------------------------------------------------------------ exit_requote, both directions (G0 fix round 1, part c)
# The plan (X23 b): ``exit_requote`` is ``None`` EXACTLY when the chain builder is ``None``, ``exit_retry_max_in_cycle`` is 0, or the build is
# ``read_only``, and set otherwise. The first build of the boot check flagged only one case (set while retry > 0 and not read-only). The three
# tests below check every case, in both directions: the boot check on a built app, the argument expression of ``build()`` (run against the real
# ``_make_exit_requote`` with a stand-in builder), and the function itself.
_CASES = [
    # (builder present, exit_retry_max_in_cycle, read_only, the engine's exit_requote is set) -> is a problem
    pytest.param(False, 3, False, False, False, id="no-builder-none-ok"),
    pytest.param(False, 3, False, True, True, id="no-builder-but-set"),
    pytest.param(True, 0, False, False, False, id="retry-0-none-ok"),
    pytest.param(True, 0, False, True, True, id="retry-0-but-set"),
    pytest.param(True, 3, True, False, False, id="read-only-none-ok"),
    pytest.param(True, 3, True, True, True, id="read-only-but-set"),
    pytest.param(True, 3, False, True, False, id="normal-set-ok"),
    pytest.param(True, 3, False, False, True, id="normal-but-none"),
]


@pytest.mark.parametrize(("builder", "retry", "read_only", "is_set", "problem"), _CASES)
def test_exit_requote_none_exactly_when_the_plan_says_in_both_directions(tmp_path, builder, retry, read_only, is_set, problem):
    """``exit_requote`` set although it must be None (no builder, retry 0, read-only), and None although it must be set (a builder, retry above 0,
    not read-only), are both named by the boot check. A check that flags one direction only passes the other lost link in silence."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", "TBOT_LONG_TERM_ENABLED": "true"})
    try:
        app.config["exit_retry_max_in_cycle"] = retry
        app.read_only = read_only
        app.engine.exit_requote = (lambda occ: None) if is_set else None
        found = [p for p in w.built_app_problems(app, builder_present=builder) if "exit_requote" in p]
        assert bool(found) is problem, (found, builder, retry, read_only, is_set)
    finally:
        app.read_only = False
        app.close()


class _Builder:
    """A stand-in for the Webull chain builder: ``_make_exit_requote`` only keeps a reference to it until a sale is retried."""

    def refresh(self, *args, **kwargs):          # pragma: no cover - never called here
        raise AssertionError("the exit reader must not be called while it is built")


@pytest.mark.parametrize("read_only", [False, True])
@pytest.mark.parametrize("retry", [0, 1, 3])
@pytest.mark.parametrize("builder", [None, _Builder()], ids=["no-builder", "builder"])
def test_the_exit_requote_argument_gives_none_exactly_when_the_plan_says(source, builder, retry, read_only):
    """The argument expression ``build()`` hands to ``Engine(exit_requote=...)``, run against the real ``_make_exit_requote``: None for no builder,
    retry 0 and a read-only build, a reader otherwise. A lost ``read_only=read_only``, a ``>= 0`` for the ``> 0`` and a function that forgets the
    read-only case each change one row of this table."""
    import ast

    from tbot.app import _make_exit_requote

    engine_call = next(c for c in w._calls(w._function(ast.parse(source), "build"), "Engine"))
    expression = ast.unparse(w._keywords(engine_call)["exit_requote"])
    got = eval(expression, {"_make_exit_requote": _make_exit_requote, "webull_chain_builder": builder,
                            "config": {"exit_retry_max_in_cycle": retry}, "read_only": read_only})
    should_be_none = builder is None or retry == 0 or read_only
    assert (got is None) is should_be_none, (expression, builder, retry, read_only, got)
