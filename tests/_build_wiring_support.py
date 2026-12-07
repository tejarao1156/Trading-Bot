"""``build()``'s ``long_term`` wiring, pinned (X23 of ``docs/PLAN-2026-12-05-REMOVE-UNWANTED.md``, built in G0 of the removal).

Why: the differential test (``tests/test_removal_differential.py``) wires its own engine and proposer. It copies ``build()``'s wiring and
cannot see ``build()``. A group of the removal that cuts the drive, desk, MACD/RSI or exit-arm arguments on the same lines can lose one
link of ``long_term``'s wiring with no error: no test and no boot check fails, and ``long_term`` stops buying, selling or counting.

Two parts, both used by ``tests/test_build_wiring_is_pinned.py``:

(a) ``source_problems(source)``: reads ``app.py``'s syntax tree. Every keyword of ``build()``'s ``Engine(...)`` call and of its
    ``_make_proposer(...)`` call must fit **base - cuts <= keywords <= base**, where *base* is the list taken from ``34d2eecf`` and *cuts* are
    the names that a group of the removal cuts (named exactly below; a group may not add a name to them). So the check passes at G0, where the
    cuts are still there, and on the rollback tree. A lost keyword and a NEW keyword that nobody listed both fail it. Then the single links.
(b) ``built_app_problems(app)``: the boot check of every group, on the built app (``long_term_enabled`` true). ``boot_check()`` builds one in a
    scratch folder and prints the result; a group's boot check calls it (``python tests/_build_wiring_support.py``, run from a folder with no
    ``.env``, with no Postgres address in the environment).
"""
from __future__ import annotations

import ast
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "tbot" / "app.py"

# ----------------------------------------------------------------------------------------------- the lists of 34d2eecf
ENGINE_BASE = frozenset({
    "ladder", "portfolio", "drawdown_halt", "consecutive_loss_halt", "exit_rules", "broker", "config", "fetch_news", "fetch_chain",
    "propose", "on_order", "known_order_key", "marks", "held_quotes", "held_reads", "entry_reads", "entry_read_book_source", "fetch_bars",
    "macd_rsi_exit", "macd_rsi_take_profit", "long_term_lot", "long_term_trades_today_fn", "refresh_promoted_strategies", "dry_run",
    "exit_requote", "exit_arms_enabled", "exit_shadow_conn", "position_snapshot_conn",
})
"""The 28 keywords of ``build()``'s ``Engine(...)`` call at ``34d2eecf`` (``app.py:13643-13745``). It holds no drive keyword."""
ENGINE_CUTS = frozenset({"macd_rsi_exit", "macd_rsi_take_profit",      # G8
                         "exit_arms_enabled", "exit_shadow_conn"})     # G6
PROPOSER_BASE = frozenset({"desk_fires", "bar_stage", "macd_rsi", "long_term_log", "entry_iv", "exit_rules"})
"""The keywords of ``build()``'s ``_make_proposer(...)`` call at ``34d2eecf`` (``app.py:13673-13677``). The drive log is its third POSITIONAL
argument: it is not a keyword, so this check does not see it (a lost one is a ``TypeError`` at build, and X25 catches it). ``fetch_bars=`` of the
engine is in the list and is not a cut: it feeds only the trend rung of untagged lots and G10's trend shadow."""
PROPOSER_CUTS = frozenset({"desk_fires",                               # G7
                           "macd_rsi"})                                # G8
EXIT_REQUOTE_ARGUMENT = (
    '_make_exit_requote(webull_chain_builder if int(config["exit_retry_max_in_cycle"]) > 0 else None, read_only=read_only)')
"""The argument expression of ``exit_requote=`` at ``34d2eecf`` (``app.py:13719-13721``), as ``ast.unparse`` writes it."""
SEEDS = ("_seed_todays_spend", "_seed_r7_exempt_friction", "_seed_profit_cooloff", "_seed_stop_sales")
"""The four restart seeds (``app.py:13736-13741``), in the order ``build()`` calls them."""
PORTFOLIO_LINE = "dashboard.portfolio = engine.portfolio"

# ------------------------------------------------------------------------------- the F2 entry gate (G-W, 6 Dec 2026; added to the pin on 7 Dec 2026)
F2_GATE_KEYWORD = "long_term_gate"
"""The one new keyword of ``_make_proposer(...)`` since ``34d2eecf`` (G-W). It is NOT in ``PROPOSER_BASE`` (that list is the 34d2eecf one and a group may
not change it); it is required exactly when the tree holds the gate (``app.py`` imports ``long_term_entry_gate``), so the pin still passes on a tree
without the gate (the rollback of G-W). Why it must stay: with the shipped switch ``multi_tf`` and no gate object the proposer refuses EVERY ``long_term``
buy (``inputs_not_wired``), with no error and with the old suite (held at ``legacy_1m``) green."""
F2_GATE_MODULE = "long_term_entry_gate"
F2_LT_GATE_ASSIGNMENT_NEEDLES = ("EntryGateRuntime(", "PriorSessionLoader(bar_stage.recorder", "config.get('long_term_enabled') is True", "not read_only")
"""The pieces of ``lt_gate = (EntryGateRuntime(PriorSessionLoader(bar_stage.recorder, ...)) if long_term is on and not read-only else None)`` of ``build()``."""


def _function(tree: ast.AST, name: str, *, inside: str | None = None) -> ast.FunctionDef | None:
    scope = tree
    if inside is not None:
        scope = next((n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == inside), None)
        if scope is None:
            return None
    found = [n for n in ast.walk(scope) if isinstance(n, ast.FunctionDef) and n.name == name]
    return found[0] if found else None


def _calls(scope: ast.AST, name: str) -> list[ast.Call]:
    return [n for n in ast.walk(scope) if isinstance(n, ast.Call) and ast.unparse(n.func) == name]


def _keywords(call: ast.Call) -> dict[str, ast.expr]:
    return {k.arg: k.value for k in call.keywords if k.arg is not None}


def _fit(label: str, got: set[str], base: frozenset[str], cuts: frozenset[str]) -> list[str]:
    out: list[str] = []
    lost = sorted((base - cuts) - got)
    if lost:
        out.append(f"{label} lost keyword(s) {lost}: not in the cuts of the removal, so they must stay")
    new = sorted(got - base)
    if new:
        out.append(f"{label} gained keyword(s) {new} that the base list does not hold: list them (and say why) in tests/_build_wiring_support.py")
    return out


def f2_gate_problems(source: str, tree: ast.AST, build: ast.FunctionDef, pkw: dict[str, ast.expr], apps: list[ast.Call]) -> list[str]:
    """The F2 gate's links, checked only on a tree that holds the gate (``app.py`` imports its module): the object is built in ``build()``, the proposer and
    ``Application(...)`` both get it, ``run_once`` prepares it once a cycle, and ``_long_term_intents`` asks it once. A lost link refuses every buy silently."""
    if F2_GATE_MODULE not in source:
        return []
    problems: list[str] = []
    gate_assigns = [n for n in build.body if isinstance(n, ast.Assign) and [ast.unparse(t) for t in n.targets] == ["lt_gate"]]
    if len(gate_assigns) != 1:
        problems.append("build() must assign lt_gate (the F2 gate's object) as one top-level statement, exactly once")
    else:
        text = ast.unparse(gate_assigns[0].value)
        for needle in F2_LT_GATE_ASSIGNMENT_NEEDLES:
            if needle not in text:
                problems.append(f"build()'s lt_gate assignment lost {needle!r}: {text!r}")
    if F2_GATE_KEYWORD not in pkw:
        problems.append(f"_make_proposer(...) lost {F2_GATE_KEYWORD}=lt_gate: with the shipped switch multi_tf every long_term buy is refused (inputs_not_wired)")
    elif ast.unparse(pkw[F2_GATE_KEYWORD]) != "lt_gate":
        problems.append(f"_make_proposer(..., {F2_GATE_KEYWORD}=) is {ast.unparse(pkw[F2_GATE_KEYWORD])!r}, it must be 'lt_gate'")
    if len(apps) == 1:
        kw = _keywords(apps[0])
        if F2_GATE_KEYWORD not in kw or ast.unparse(kw[F2_GATE_KEYWORD]) != "lt_gate":
            problems.append("Application(...) does not get long_term_gate=lt_gate: the pre-tick step prepares nothing, so the gate refuses every buy (inputs_stale)")
    run_once = _function(tree, "run_once", inside="Application")
    prepares = [c for c in ast.walk(run_once)
                if isinstance(c, ast.Call) and ast.unparse(c.func) == "self._prepare_long_term_gate"] if run_once is not None else []
    if len(prepares) != 1:
        problems.append("Application.run_once must call self._prepare_long_term_gate(...) exactly once (before the tick)")
    prepare = _function(tree, "_prepare_long_term_gate", inside="Application")
    if prepare is None or not [c for c in ast.walk(prepare) if isinstance(c, ast.Call) and ast.unparse(c.func) == "gate.prepare"]:
        problems.append("Application._prepare_long_term_gate does not call gate.prepare(at): the gate's inputs are never prepared")
    intents = _function(tree, "_long_term_intents")
    verdicts = [c for c in ast.walk(intents) if isinstance(c, ast.Call) and ast.unparse(c.func) == "entry_gate_verdict"] if intents is not None else []
    if len(verdicts) != 1:
        problems.append("_long_term_intents must call entry_gate_verdict(...) exactly once")
    elif len(verdicts[0].args) < 2 or ast.unparse(verdicts[0].args[1]) != "long_term_gate":
        problems.append("_long_term_intents' entry_gate_verdict(...) is not handed long_term_gate as its runtime")
    proposer_fn = _function(tree, "_make_proposer")
    handed = [c for c in ast.walk(proposer_fn) if isinstance(c, ast.Call) and ast.unparse(c.func) == "_long_term_intents"
              and F2_GATE_KEYWORD in {k.arg for k in c.keywords}] if proposer_fn is not None else []
    if not handed:
        problems.append("_make_proposer does not hand long_term_gate on to _long_term_intents")
    return problems


def source_problems(source: str) -> list[str]:
    """Every way ``build()`` in this ``app.py`` source differs from the wiring that ``long_term`` needs. ``[]`` is a pass."""
    tree = ast.parse(source)
    build = _function(tree, "build")
    if build is None:
        return ["app.py holds no function build()"]
    problems: list[str] = []

    # ---- the keywords of the two big calls
    engines = _calls(build, "Engine")
    proposers = _calls(build, "_make_proposer")
    if len(engines) != 1:
        return [f"build() must hold exactly one Engine(...) call, it holds {len(engines)}"]
    engine = engines[0]
    ekw = _keywords(engine)
    problems += _fit("Engine(...)", set(ekw), ENGINE_BASE, ENGINE_CUTS)
    if len(proposers) != 1:                                # ``propose=_make_proposer(...)`` is one expression: a lost ``propose=`` takes the call with it
        return [*problems, f"build() must hold exactly one _make_proposer(...) call, it holds {len(proposers)}"]
    proposer = proposers[0]
    pkw = _keywords(proposer)
    problems += _fit("_make_proposer(...)", set(pkw) - {F2_GATE_KEYWORD}, PROPOSER_BASE, PROPOSER_CUTS)       # the F2 gate keyword is checked by f2_gate_problems

    # ---- the proposer's long_term links
    for key, text in (("long_term_log", "long_term_log_obj"), ("bar_stage", "bar_stage"), ("exit_rules", "exit_rules")):
        if key in pkw and ast.unparse(pkw[key]) != text:
            problems.append(f"_make_proposer(..., {key}=) is {ast.unparse(pkw[key])!r}, it must be {text!r}")
    for call, label in ((proposer, "_make_proposer(...)"), (engine, "Engine(...)")):
        if "exit_rules" in _keywords(call) and ast.unparse(_keywords(call)["exit_rules"]) != "exit_rules":
            problems.append(f"{label} does not get the one exit_rules object")

    # ---- Application(...) gets the bar stage
    apps = _calls(build, "Application")
    if len(apps) != 1:
        problems.append(f"build() must hold exactly one Application(...) call, it holds {len(apps)}")
    elif "bar_stage" not in _keywords(apps[0]) or ast.unparse(_keywords(apps[0])["bar_stage"]) != "bar_stage":
        problems.append("Application(...) does not get bar_stage=bar_stage: no direction, so no long_term buy ever again")

    # ---- the F2 entry gate (G-W): only when this tree holds it
    problems += f2_gate_problems(source, tree, build, pkw, apps)

    # ---- the seed of the long_term file from the ledger
    seeds = [c for c in _calls(build, "long_term_log_obj.seed_from_ledger")
             if [ast.unparse(a) for a in c.args] == ["conn"] and {k.arg: ast.unparse(k.value) for k in c.keywords} == {"strategy": "LONG_TERM"}]
    if len(seeds) != 1:
        problems.append("build() does not call long_term_log_obj.seed_from_ledger(conn, strategy=LONG_TERM) exactly once")

    # ---- exit_requote is passed with the argument expression of 34d2eecf
    expected_requote = ast.unparse(ast.parse(EXIT_REQUOTE_ARGUMENT, mode="eval").body)       # the same text, whichever quote marks the source uses
    if "exit_requote" in ekw and ast.unparse(ekw["exit_requote"]) != expected_requote:
        problems.append(f"Engine(..., exit_requote=) is {ast.unparse(ekw['exit_requote'])!r}, it must be {expected_requote!r}")

    # ---- the four restart seeds: top-level statements of build(), after Engine(...), before `dashboard.portfolio = engine.portfolio`
    top = list(build.body)
    engine_end = engine.end_lineno or engine.lineno
    portfolio_stmts = [s for s in top if ast.unparse(s) == PORTFOLIO_LINE]
    if len(portfolio_stmts) != 1:
        problems.append(f"build() must hold the top-level statement `{PORTFOLIO_LINE}` exactly once")
        portfolio_line = None
    else:
        portfolio_line = portfolio_stmts[0].lineno
    seed_lines: list[int] = []
    for name in SEEDS:
        stmts = [s for s in top if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) and ast.unparse(s.value.func) == name]
        if len(stmts) != 1:
            problems.append(f"{name}(...) must be one top-level statement of build() (not inside a block that swallows errors): "
                            f"found {len(stmts)}")
            continue
        seed_lines.append(stmts[0].lineno)
        if stmts[0].lineno <= engine_end:
            problems.append(f"{name}(...) is called before Engine(...) has been built")
        if portfolio_line is not None and stmts[0].lineno >= portfolio_line:
            problems.append(f"{name}(...) is called after `{PORTFOLIO_LINE}`")
    if len(seed_lines) == len(SEEDS) and seed_lines != sorted(seed_lines):
        problems.append(f"the four restart seeds are not called in the order {SEEDS}")

    # ---- _on_order books the long_term lot
    on_order = _function(build, "_on_order")
    if on_order is None or not _calls(on_order, "_note_long_term"):
        problems.append("build()'s _on_order does not call _note_long_term: a long_term fill is not tagged and the lot looks untagged")

    # ---- the what-if record is written every cycle
    shadow = _function(tree, "_record_shadow_loop", inside="Application")
    if shadow is None or not [c for c in ast.walk(shadow) if isinstance(c, ast.Call) and ast.unparse(c.func).endswith("record_forward_cycle")]:
        problems.append("Application._record_shadow_loop does not call record_forward_cycle: long_term's what-if record stops, with no warning")
    return problems


# --------------------------------------------------------------------------------------------- (b) the boot check
def _closure(fn, name: str):
    """A variable ``build`` closed over, read without changing ``build`` (the way ``tests/test_blind_w1_app.py`` does)."""
    code = getattr(fn, "__code__", None)
    if code is None:                                                  # a hook set to None, or to something that is not a function
        return _MISSING
    for var, cell in zip(code.co_freevars, fn.__closure__ or (), strict=True):
        if var == name:
            return cell.cell_contents
    return _MISSING


_MISSING = object()


def requote_problems(app, *, builder_present: bool) -> list[str]:
    """``exit_requote`` is ``None`` EXACTLY when the chain builder is ``None``, ``exit_retry_max_in_cycle`` is 0, or the build is ``read_only`` (a reporting
    build), and set otherwise (``_make_exit_requote``, ``app.py``). Both directions are checked. ``builder_present`` says whether the built app has a Webull
    chain builder: the boot check has none (no ``.env``, so no Webull reader and no builder), so it passes ``False`` and the value must read ``None``; a test
    that stands a builder in passes ``True`` and then the "set" half is checked as well. A builder never removes the check to make it pass."""
    engine = app.engine
    should_be_none = (not builder_present) or int(app.config["exit_retry_max_in_cycle"]) <= 0 or bool(app.read_only)
    if should_be_none and engine.exit_requote is not None:
        why = ("there is no Webull chain builder" if not builder_present
               else "exit_retry_max_in_cycle is 0" if int(app.config["exit_retry_max_in_cycle"]) <= 0 else "the build is read-only")
        return [f"engine.exit_requote is set although {why} (it must be None here)"]
    if not should_be_none and engine.exit_requote is None:
        return ["engine.exit_requote is None although a chain builder is present, exit_retry_max_in_cycle is above 0 and the build is not read-only: "
                "the in-cycle retry of a sale is priced off the cycle's book"]
    return []


def built_app_problems(app, *, builder_present: bool = False) -> list[str]:
    """The boot check of every group, on a built app with ``long_term_enabled`` true. ``[]`` is a pass. ``builder_present`` is ``False`` for the boot
    check (no ``.env``, so no builder): see :func:`requote_problems`."""
    problems: list[str] = []
    engine = app.engine
    if app.config.get("long_term_enabled") is not True:
        return ["the app was not built with long_term_enabled true: the check says nothing"]
    for hook in ("long_term_lot", "long_term_trades_today_fn", "refresh_promoted_strategies", "known_order_key"):
        if getattr(engine, hook, None) is None:
            problems.append(f"engine.{hook} is not set")
    problems += requote_problems(app, builder_present=builder_present)
    if engine.position_snapshot_conn is not app.conn:
        problems.append("engine.position_snapshot_conn is not the ledger connection: position_price_snapshot rows stop (INV-01, the evening table)")
    if app.dashboard.portfolio is not engine.portfolio:
        problems.append("dashboard.portfolio is not engine.portfolio: the held-contract check of the picker sees an empty book")
    stage = _closure(engine.propose, "bar_stage")
    if stage is _MISSING or stage is not app.bar_stage:
        problems.append("the proposer's bar_stage cell is not app.bar_stage")
    if hasattr(app, "long_term_gate"):                                 # the tree holds the F2 gate (G-W): the object exists, and the proposer and the app share it
        gate_cell = _closure(engine.propose, "long_term_gate")
        if getattr(app, "read_only", False) is not True:
            if app.long_term_gate is None:
                problems.append("app.long_term_gate is None with long_term on: the F2 gate refuses every buy (inputs_not_wired)")
            if gate_cell is _MISSING or gate_cell is not app.long_term_gate:
                problems.append("the proposer's long_term_gate cell is not app.long_term_gate: the gate the pre-tick step prepares is not the one the proposer asks")
    proposer_log = _closure(engine.propose, "long_term_log")
    hook_log = _closure(engine.long_term_lot, "long_term_log_obj")
    order_log = _closure(engine.on_order, "long_term_log_obj")
    if proposer_log is _MISSING:
        problems.append("the proposer does not close over long_term_log: no long_term intent at all")
    elif hook_log is not proposer_log or order_log is not proposer_log:
        problems.append("the proposer, the engine's long_term_lot hook and _on_order do not share one LongTermLog object")
    return problems


def boot_check() -> int:
    """Build an app in a scratch folder (no ``.env``, no Postgres address) and print the result. Exit code 0 on a pass."""
    for name in ("SUPABASE_DB_URL",):
        os.environ.pop(name, None)
    from tbot.app import build

    with tempfile.TemporaryDirectory(prefix="wiring-boot-") as scratch:
        app = build({"TBOT_DATA_DIR": scratch, "TBOT_DRY_RUN": "true", "TBOT_LONG_TERM_ENABLED": "true"})
        try:
            problems = built_app_problems(app)
        finally:
            app.close()
    problems += source_problems(APP.read_text())
    for line in problems:
        print(f"WIRING PROBLEM: {line}")
    print("build() wiring: " + ("FAIL" if problems else "ok"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "src"))
    raise SystemExit(boot_check())
