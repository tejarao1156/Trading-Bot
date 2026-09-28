"""CAP-9 (docs/specs/spec-supervision/SPEC.md): a guard nothing calls must
redden the build, not pass quietly.

The mistake, found on the blind rerun (``prior-only#18`` / ``CAP9`` in
``docs/audit/BLIND-RUN-REST3.json``): ``scripts/validate_requirements.py
--dead`` lists every unreachable public symbol -- which would include a
supervision guard whose one call site got deleted -- and then, in ``main()``,
unconditionally ``return 0``. A tool that finds the exact defect this repo
keeps rediscovering ("built, tested, never called") and then reports success
anyway is decoration, not a guard. Nothing running it, whether by hand or as
part of the suite that gates every merge here, would ever see it fail.

This repository has no separate CI pipeline (no ``.github/workflows``): the
full ``pytest`` run *is* the build gate -- every merge commit in the log says
so ("full suite ... green before merge"). So the fix that actually closes
CAP-9 here is that this test suite itself runs the dead-symbol check on every
run and goes red the moment a previously-wired symbol loses its only caller,
without also going red on the 100+ symbols this repository already carries
that were never reachable from ``tbot.app`` in the first place (CLI entry
points, research/backtest tooling, dataclasses read from another process).
That second half matters as much as the first: a check that reddens the build
for pre-existing, unrelated dead code is exactly the kind of guard requirement
zero rules out -- it would block every future PR for a reason that PR did not
cause.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
import textwrap

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "validate_requirements.py"


def _load():
    """Import the script by path, independently of any other test module.

    Mirrors ``tests/test_validate_requirements.py``'s loader. ``sys.modules``
    must be populated before ``exec_module`` because the script defines
    dataclasses, whose annotations resolve through
    ``sys.modules[cls.__module__]``.
    """
    spec = importlib.util.spec_from_file_location(
        "validate_requirements_cap9", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


validator = _load()


@pytest.fixture(autouse=True)
def _no_home_directory(tmp_path_factory, monkeypatch):
    """Nothing here may read the operator's real ``~/.trading-bot``."""
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path_factory.mktemp("no-home")))


def _write_guard_package(tmp_path: pathlib.Path, *, wired: bool) -> pathlib.Path:
    """A minimal ``demo`` package with one guard function.

    ``wired=True`` is CAP-1..CAP-8's shape today: ``main`` calls the guard
    before letting a decision through. ``wired=False`` is the mutation this
    test exists to catch: the single call site is gone, exactly as SPEC.md's
    CAP-9 success line describes -- "deleting the single call site of any
    guard in this spec".
    """
    src = tmp_path / "src"
    app_body = """
        from demo.supervision import venue_halt_guard


        def main():
            if {call}:
                return "trade blocked"
            return "trade allowed"


        def build():
            return main()
        """.format(call="venue_halt_guard()" if wired else "False")
    guard_body = """
        def venue_halt_guard():
            \"\"\"CAP-1's shape: refuse rather than silently substitute.\"\"\"
            return False
        """
    (src / "demo").mkdir(parents=True, exist_ok=True)
    (src / "demo" / "__init__.py").touch()
    (src / "demo" / "app.py").write_text(textwrap.dedent(app_body))
    (src / "demo" / "supervision.py").write_text(textwrap.dedent(guard_body))
    return src


def _point_validator_at(monkeypatch, src: pathlib.Path, baseline: pathlib.Path):
    """Repoint the loaded module's globals at a synthetic tree.

    ``main()`` builds its graph from the module-level ``SRC``/``PACKAGE``
    constants and reaches it from the module-level ``ENTRY_POINTS`` tuple, so
    an end-to-end CLI test has to move all three together, plus the baseline
    path, rather than pass them as arguments the CLI does not accept.
    """
    monkeypatch.setattr(validator, "SRC", src)
    monkeypatch.setattr(validator, "PACKAGE", "demo")
    monkeypatch.setattr(validator, "ENTRY_POINTS",
                         ("demo.app:main", "demo.app:build"))
    monkeypatch.setattr(validator, "DEAD_BASELINE_PATH", baseline)


# --------------------------------------------------------------------------
# The named mistake: --dead's exit code ignored what it found.
# --------------------------------------------------------------------------

def test_a_guard_with_no_caller_did_not_fail_the_build(tmp_path, monkeypatch, capsys):
    """Deleting a guard's one call site must turn ``--dead``'s exit code red.

    Before the fix, ``main()``'s ``--dead`` branch always ``return 0``, so
    this second call returned 0 too -- indistinguishable from the guard still
    being wired. The whole point of CAP-9 is that a person watching only the
    exit code, the way a build does, sees the difference.
    """
    baseline = tmp_path / "baseline.txt"  # absent: nothing pre-accepted

    wired_src = _write_guard_package(tmp_path / "wired", wired=True)
    _point_validator_at(monkeypatch, wired_src, baseline)
    code_wired = validator.main(["--dead"])
    out_wired = capsys.readouterr().out
    assert code_wired == 0, "a guard that is still called must not fail the build"
    assert "venue_halt_guard" not in out_wired

    unwired_src = _write_guard_package(tmp_path / "unwired", wired=False)
    _point_validator_at(monkeypatch, unwired_src, baseline)
    code_unwired = validator.main(["--dead"])
    out_unwired = capsys.readouterr().out
    assert code_unwired == 1, (
        "the guard's only call site was deleted -- --dead must exit non-zero, "
        "which is the one thing a CI job or a shell 'if' can act on"
    )
    assert "demo.supervision:venue_halt_guard" in out_unwired


def test_a_guard_that_is_still_called_never_fails_the_build(tmp_path, monkeypatch, capsys):
    """Requirement zero, the other direction -- exercised through the same
    ``op_entries`` composition ``--dead`` actually uses, not a bypass of it.

    A first version of this test called ``graph.reachable(entries)`` directly
    on a package with no ``scripts/`` at all, so it never touched
    ``script_called_symbols`` or ``main()``'s widened ``--dead`` branch --
    it would have passed identically on the pre-round-3 tree, proving nothing
    about this diff's own code (flagged as decorative by the merge-gate
    verifier, ``docs/audit/fix-REST3-25-verify.md`` section 2, item 1). This
    version runs the real CLI path, with a ``scripts/`` directory present (one
    script that does not call the guard at all), so the guard's only path to
    ``reached`` is the plain ``tbot.app`` one -- proving the round-3 widening
    adds to that path rather than replacing it.

    Mutation: in ``main()``'s ``--dead`` branch, narrow
    ``op_entries = tuple(ENTRY_POINTS) + script_called_symbols(...)`` to
    ``op_entries = script_called_symbols(...)`` alone -- a plausible slip
    when adding script entries, and the mirror image of the false positive
    round 3 actually fixed. ``venue_halt_guard``'s only caller is inside
    ``src/tbot``, not any script, so it would drop out of ``reached``
    entirely and get reported dead despite never losing its real caller.
    """
    baseline = tmp_path / "baseline.txt"
    wired_src = _write_guard_package(tmp_path / "wired-only", wired=True)
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    (scripts_dir / "unrelated_tool.py").write_text(textwrap.dedent("""
        def run():
            return "does not call venue_halt_guard"
        """))
    _point_validator_at(monkeypatch, wired_src, baseline)
    monkeypatch.setattr(validator, "SCRIPTS", scripts_dir)

    code = validator.main(["--dead"])
    out = capsys.readouterr().out
    assert code == 0, (
        "a guard reachable from tbot.app must not fail the build just "
        "because scripts/ entries are folded into the same reachability "
        "pass alongside it"
    )
    assert "venue_halt_guard" not in out


# --------------------------------------------------------------------------
# Requirement zero: pre-existing, unrelated dead code must not block the
# build. Without this a first run over this repository's own 100+ symbols
# that were never on the entry-point path (CLI tools, research scripts,
# dataclasses another process reads) would fail every PR, forever, for
# nothing any of them did.
# --------------------------------------------------------------------------

def test_baseline_dead_code_does_not_redden_the_build(tmp_path):
    """A symbol already known dead is not "newly dead" just for existing.

    ``never_called_helper`` is dead in this synthetic tree from the start --
    it is not a guard whose caller regressed, it is ordinary unreferenced
    code the way most of this repository's 127 currently-dead symbols are.
    Once it is in the baseline, the check must stay green.
    """
    src = tmp_path / "src"
    (src / "demo").mkdir(parents=True)
    (src / "demo" / "__init__.py").touch()
    (src / "demo" / "app.py").write_text(textwrap.dedent("""
        def main():
            return 1
        """))
    (src / "demo" / "extras.py").write_text(textwrap.dedent("""
        def never_called_helper():
            return 2
        """))
    graph = validator.CallGraph.build(src, "demo")
    reach = graph.reachable(("demo.app:main",))
    dead = {s.node_id for s in reach.dead_symbols()}
    assert "demo.extras:never_called_helper" in dead

    empty_baseline = validator.newly_dead_symbols(reach, baseline=set())
    assert {s.node_id for s in empty_baseline} == {"demo.extras:never_called_helper"}, (
        "with no baseline, pre-existing dead code is reported as new -- "
        "unknown is not zero, and a first run must not silently pass"
    )

    accepted = {"demo.extras:never_called_helper"}
    still_green = validator.newly_dead_symbols(reach, baseline=accepted)
    assert still_green == [], "a symbol the baseline already accepts must not fail the build"


def test_dead_baseline_file_round_trips_through_load_dead_baseline(tmp_path):
    """The on-disk format: one node id per line, blank lines and '#' comments ignored."""
    path = tmp_path / "dead_symbols_baseline.txt"
    path.write_text(
        "# known dead, accepted -- see docs/audit/BLIND-RUN-REST3.json prior-only#18\n"
        "demo.extras:never_called_helper\n"
        "\n"
        "demo.other:AlsoDead\n"
    )
    baseline = validator.load_dead_baseline(path)
    assert baseline == {"demo.extras:never_called_helper", "demo.other:AlsoDead"}


def test_a_baseline_reason_did_not_become_part_of_the_symbol_id(tmp_path):
    """REST3-25 round 2: a trailing ``# reason`` must not defeat the match.

    Round 2 asked for every baseline entry to carry a one-line reason. The
    obvious place to put it is on the symbol's own line, but
    ``load_dead_baseline`` used to keep the *whole* stripped line, reason
    included, as the "node id" -- so a symbol written as
    ``demo.extras:never_called_helper  # some reason`` would never match the
    bare node id ``dead_symbols()`` actually reports, and the entry would
    silently stop suppressing anything. Regression: reinstate
    ``line.strip()`` in place of ``line.split("#", 1)[0].strip()`` and this
    fails because the baseline set gains the reason text instead of the
    symbol.
    """
    path = tmp_path / "dead_symbols_baseline.txt"
    path.write_text(
        "demo.extras:never_called_helper  # accepted, see docs/audit/x\n"
        "demo.other:AlsoDead#no space before the hash either\n"
    )
    baseline = validator.load_dead_baseline(path)
    assert baseline == {"demo.extras:never_called_helper", "demo.other:AlsoDead"}, (
        "a trailing '# reason' must be stripped, not folded into the symbol id"
    )


def test_missing_baseline_file_is_empty_not_an_error(tmp_path):
    """A baseline that has never been written is not the same as 'nothing is dead'.

    ``load_dead_baseline`` must not raise on a missing file -- this runs
    inside a CI check, and a cycle-shaped tool in this repository never
    raises for an absent-but-expected input -- and must not silently accept
    everything either. Absence means an empty baseline, so a first run
    reports the truth instead of passing by accident.
    """
    missing = tmp_path / "does-not-exist.txt"
    assert validator.load_dead_baseline(missing) == set()


# --------------------------------------------------------------------------
# Against the real repository: the shipped baseline must actually cover
# what is dead in this tree today, so the suite -- this project's CI -- does
# not go red on merge for a defect nobody introduced this session, and *does*
# go red the moment a real guard's caller disappears without the baseline
# being told about it on purpose.
# --------------------------------------------------------------------------

def test_the_real_tree_has_no_dead_symbols_outside_the_shipped_baseline():
    """This is ``validate_requirements.py --dead`` "running in CI".

    There is no ``.github/workflows`` in this repository; the full pytest
    run gates every merge instead (see the merge commits in the log). This
    test is that gate for CAP-9: it gives the exact same verdict
    ``python scripts/validate_requirements.py --dead`` would give a human at
    a shell, against the real ``src/tbot`` tree, every time the suite runs --
    entries widened by REST3-25 round 3 to include every operator script
    under ``scripts/``, the same widening ``main()``'s own ``--dead`` branch
    applies (see ``script_called_symbols``).
    """
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    op_entries = tuple(validator.ENTRY_POINTS) + validator.script_called_symbols(
        graph, validator.SCRIPTS, validator.ENTRY_POINTS)
    reach = graph.reachable(op_entries)
    baseline = validator.load_dead_baseline()
    new_dead = validator.newly_dead_symbols(reach, baseline)
    assert new_dead == [], (
        f"{len(new_dead)} symbol(s) went dead without the baseline being told: "
        f"{[s.node_id for s in new_dead]}. If this deletion was intended, add "
        "the symbol(s) to scripts/dead_symbols_baseline.txt. If it was not, "
        "something reachable just lost its only caller."
    )


def test_the_shipped_baseline_only_lists_symbols_that_still_exist():
    """A baseline entry for a symbol that was deleted outright is silent rot.

    It would still suppress nothing (the symbol can never reappear in
    ``dead_symbols()``), but a stale line here means nobody has looked at
    this file since the code moved, which is exactly the kind of quiet drift
    this repository keeps finding.
    """
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    known = set(graph.symbols)
    baseline = validator.load_dead_baseline()
    stale = baseline - known
    assert stale == set(), f"baseline entries with no matching symbol: {sorted(stale)}"


def test_dead_flag_exits_non_zero_against_a_forced_regression_on_the_real_tree(monkeypatch):
    """Mutation proof, on the real tree: force one baseline-known-dead symbol
    to look newly-dead by emptying the baseline, and confirm ``main(["--dead"])``
    actually reports it as non-zero -- proving the CLI wiring, not just the
    library function, carries the fix.
    """
    baseline = validator.load_dead_baseline()
    if not baseline:
        pytest.skip("no pre-existing dead symbols on this tree to prove against")
    empty = pathlib.Path("/nonexistent/does-not-exist-cap9-baseline.txt")
    monkeypatch.setattr(validator, "DEAD_BASELINE_PATH", empty)
    code = validator.main(["--dead"])
    assert code == 1, "an empty baseline against a tree with known dead code must fail the build"


# --------------------------------------------------------------------------
# REST3-25 round 2: some baseline entries are dead only until a named group's
# wiring lands (exits v2's G-C and G-F), not forever. Nothing in
# ``newly_dead_symbols`` notices when that landing happens -- an unused
# baseline entry simply suppresses nothing and stays silent -- so a "pending
# G-<x>" entry needs its own check, or it rots in the file past the day its
# owner wired the symbol in.
# --------------------------------------------------------------------------

def test_a_pending_wiring_entry_outlived_its_owner():
    """The mistake this guards: a "pending" baseline line nobody ever removes.

    Once the owner group named in a ``# pending G-<x>`` comment wires its
    symbol in, that symbol gets a real caller and drops out of
    ``dead_symbols()`` -- but the baseline line itself does not disappear on
    its own, and no other test reads baseline comments, so the stale entry
    would sit there indefinitely, silently claiming a group's work is still
    outstanding after it has landed. This is
    ``validate_requirements.py --dead`` "running in CI" for that half of
    round 2, the same way ``test_the_real_tree_has_no_dead_symbols_outside_
    the_shipped_baseline`` is for the other half.
    """
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    reach = graph.reachable()
    dead = {s.node_id for s in reach.dead_symbols()}
    pending = validator.parse_pending_baseline()
    landed = {symbol: group for symbol, group in pending.items() if symbol not in dead}
    assert landed == {}, (
        f"{len(landed)} baseline entr{'y is' if len(landed) == 1 else 'ies are'} marked "
        f"'pending' but already wired: {landed}. Remove them from "
        "scripts/dead_symbols_baseline.txt -- the named group's wiring landed, so the "
        "symbol is no longer dead and the pending line has nothing left to explain."
    )


def test_pending_baseline_entry_names_its_owner_group(tmp_path):
    """Unit-level mutation proof for ``parse_pending_baseline`` and the
    staleness check above, independent of whatever this tree's own pending
    entries say today.

    Before this parser existed, a baseline could carry a symbol that was
    only meant to be dead *until* some group's work landed with no way to
    tell that apart from a symbol nobody will ever wire -- so "pending"
    entries could rot past their owner's landing forever, exactly the drift
    CLAUDE.md's "a component that is built, tested and never called is not a
    feature" keeps finding elsewhere in this repo.
    """
    baseline = tmp_path / "baseline.txt"
    baseline.write_text(
        "demo.extras:permanently_dead  # CLI tool, never on the entry path\n"
        "demo.extras:not_yet_wired  # pending G-C: will be wired by G-C\n"
    )
    pending = validator.parse_pending_baseline(baseline)
    assert pending == {"demo.extras:not_yet_wired": "G-C"}, (
        "a plain reason without 'pending G-<x>' must not be picked up as pending"
    )

    # Before G-C lands: still dead, nothing to flag.
    dead_before = {"demo.extras:permanently_dead", "demo.extras:not_yet_wired"}
    landed_before = {s: g for s, g in pending.items() if s not in dead_before}
    assert landed_before == {}

    # G-C's wiring lands: not_yet_wired gains a caller and drops out of
    # dead_symbols() -- the mutation this test is named after is a
    # ``parse_pending_baseline`` (or the check above) that returns {} always,
    # which would make this assertion pass even though nothing was checked.
    dead_after = {"demo.extras:permanently_dead"}
    landed_after = {s: g for s, g in pending.items() if s not in dead_after}
    assert landed_after == {"demo.extras:not_yet_wired": "G-C"}, (
        "once the symbol is reachable again, the pending entry must be flagged "
        "as stale, not silently kept forever"
    )


def test_pending_baseline_is_empty_when_nothing_is_marked_pending(tmp_path):
    """A baseline with only permanent entries must not be treated as pending.

    Guards against a regex too eager to match. A first version of this test
    used only this repository's own two-entry shipped baseline as its
    fixture, and neither of its comments happens to contain a ``G-\\w+``
    substring even once the "pending" keyword is dropped from the pattern --
    so it passed by coincidence of that sample's text, not by exercising the
    keyword requirement at all (flagged as decorative by the merge-gate
    verifier, ``docs/audit/fix-REST3-25-verify.md`` section 2, item 2). This
    fixture instead names a real group id in a comment that is *not* a
    pending marker -- exactly the shape a future edit to this file could
    plausibly write -- so the "pending" keyword is the only thing standing
    between a correct empty result and a false positive.

    Mutation: widen ``_PENDING_RE`` from ``r"pending\\s+(G-\\w+)"`` to
    ``r"(G-\\w+)"``, dropping the "pending" keyword requirement -- and the
    assertion below fails, because ``AlsoDead``'s comment mentions ``G-C``
    without ever marking it pending.
    """
    baseline = tmp_path / "baseline.txt"
    baseline.write_text(
        "demo.extras:never_called_helper\n"
        "demo.other:AlsoDead  # superseded by G-C's replacement, not the "
        "'pending' keyword\n"
    )
    assert validator.parse_pending_baseline(baseline) == {}, (
        "a comment that merely mentions a group id (G-C) without the "
        "literal 'pending' keyword must not be picked up as a pending entry"
    )


def test_pending_baseline_missing_file_is_empty_not_an_error(tmp_path):
    """Same "unknown is not zero" contract as ``load_dead_baseline``: a
    missing file is an empty map, never a traceback, since this is read on
    the same pytest-collection path a malformed or absent file must not
    crash.
    """
    missing = tmp_path / "does-not-exist.txt"
    assert validator.parse_pending_baseline(missing) == {}


# --------------------------------------------------------------------------
# REST3-25 round 3: the merge gate refused round 2 on the combined tree
# because EX-R's replay tooling started calling `single_source_snapshots`
# and `minute_closes_from_spot` only from `scripts/replay_exits_v2.py` --
# `CallGraph` only ever parses `src/tbot`, so a symbol reached exclusively
# from a script had no path into `reached` and `--dead` reported it dead. A
# false positive, not a regression
# (docs/audit/fix-REST3-25-round3-required.md): an operator script is as
# real an entry point as `tbot.app`, and this section proves the fix draws
# that line in exactly the right place -- a script's own call counts, a
# test's does not, and a symbol with no caller anywhere is still caught.
# --------------------------------------------------------------------------

def _write_script_called_package(tmp_path: pathlib.Path, *,
                                 called_from_script: bool) -> tuple[pathlib.Path, pathlib.Path]:
    """A ``demo`` package where ``replay_helper`` has no caller inside src/ at
    all. ``called_from_script=True`` gives it its one and only caller in a
    script under a synthetic ``scripts/`` dir, mirroring EX-R's
    ``single_source_snapshots``; ``False`` leaves it with no caller
    anywhere, exactly like ordinary dead code.
    """
    src = tmp_path / "src"
    (src / "demo").mkdir(parents=True, exist_ok=True)
    (src / "demo" / "__init__.py").touch()
    (src / "demo" / "app.py").write_text(textwrap.dedent("""
        def main():
            return 1


        def build():
            return main()
        """))
    (src / "demo" / "replay.py").write_text(textwrap.dedent("""
        def replay_helper():
            \"\"\"Only an operator-run replay script calls this, on purpose --
            it is not part of the live trading loop.\"\"\"
            return "replayed"
        """))
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir(exist_ok=True)
    if called_from_script:
        (scripts_dir / "replay_tool.py").write_text(textwrap.dedent("""
            from demo.replay import replay_helper


            def run():
                return replay_helper()
            """))
    else:
        (scripts_dir / "replay_tool.py").write_text(textwrap.dedent("""
            def run():
                return "does not call replay_helper"
            """))
    return src, scripts_dir


def test_a_function_called_only_from_a_script_was_reported_dead(tmp_path):
    """The named mistake: EX-R's real callers, reproduced in miniature.

    Before this fix, the only entries ever fed to ``graph.reachable()`` were
    ``ENTRY_POINTS`` -- ``script_called_symbols`` did not exist, so a symbol
    whose one and only caller lived in a script was indistinguishable from
    one nothing called at all. Mutation: compute ``dead`` from
    ``graph.reachable(("demo.app:main", "demo.app:build"))`` alone, without
    folding in ``script_called_symbols``'s entries -- exactly what ``--dead``
    did before round 3 -- and the first assertion below fails.
    """
    entries = ("demo.app:main", "demo.app:build")

    src_called, scripts_called = _write_script_called_package(
        tmp_path / "called", called_from_script=True)
    graph_called = validator.CallGraph.build(src_called, "demo")
    op_entries = entries + validator.script_called_symbols(graph_called, scripts_called, entries)
    dead_called = {s.node_id for s in graph_called.reachable(op_entries).dead_symbols()}
    assert "demo.replay:replay_helper" not in dead_called, (
        "a symbol whose only caller is an operator script under scripts/ must "
        "count as reachable, not dead"
    )

    src_uncalled, scripts_uncalled = _write_script_called_package(
        tmp_path / "uncalled", called_from_script=False)
    graph_uncalled = validator.CallGraph.build(src_uncalled, "demo")
    op_entries_u = entries + validator.script_called_symbols(graph_uncalled, scripts_uncalled, entries)
    dead_uncalled = {s.node_id for s in graph_uncalled.reachable(op_entries_u).dead_symbols()}
    assert "demo.replay:replay_helper" in dead_uncalled, (
        "a symbol with no caller anywhere -- not in src/, not in scripts/ -- "
        "must still be reported dead: this fix widens where a caller may "
        "live, it does not stop catching a symbol with none"
    )


def _write_script_receiver_package(tmp_path: pathlib.Path, *,
                                   called_from_script: bool) -> tuple[pathlib.Path, pathlib.Path]:
    """A ``demo`` package where ``Widget.spin`` has no *direct-import* caller
    -- only a script that gets a ``Widget`` back from a function call and
    then calls ``.spin()`` on the result. This is EX-R's real, harder
    trigger in miniature: ``scripts/replay_exit_edge.py`` does
    ``summary = replay_cached_sessions(...)`` then, for each
    ``session in summary.sessions``, ``session.refusals_line()`` -- a script
    import table can type ``replay_cached_sessions`` but not what iterating
    ``summary.sessions`` yields.
    """
    src = tmp_path / "src"
    (src / "demo").mkdir(parents=True, exist_ok=True)
    (src / "demo" / "__init__.py").touch()
    (src / "demo" / "app.py").write_text(textwrap.dedent("""
        def main():
            return 1


        def build():
            return main()
        """))
    (src / "demo" / "widgets.py").write_text(textwrap.dedent("""
        class Widget:
            def spin(self):
                return "spinning"


        def make_widget():
            return Widget()
        """))
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir(exist_ok=True)
    if called_from_script:
        (scripts_dir / "spin_tool.py").write_text(textwrap.dedent("""
            from demo.widgets import make_widget


            def run():
                widget = make_widget()
                return widget.spin()
            """))
    else:
        (scripts_dir / "spin_tool.py").write_text(textwrap.dedent("""
            from demo.widgets import make_widget


            def run():
                return make_widget()
            """))
    return src, scripts_dir


def test_a_method_called_through_an_unresolved_script_receiver_was_reported_dead(tmp_path):
    """The harder half of the same mistake. EX-R's actual trigger
    (``single_source_snapshots(...)``) resolves through a plain import, but
    round 3 also has to cover ``session.refusals_line()`` in
    ``scripts/replay_exit_edge.py``, where ``session`` is a loop variable
    over a constructed object's own attribute -- nothing in a script's
    import table can type it. Mutation: in ``_resolve_script_dotted``,
    change the local-variable fallback (``return None, (rest[-1] if rest
    else None)``) to ``return None, None`` -- the pre-round-3 shape, which
    drops every such call silently -- and the first assertion below fails,
    because ``spin`` never joins the attribute-name fixpoint even after
    ``Widget`` is reached by the direct call to ``make_widget``.
    """
    entries = ("demo.app:main", "demo.app:build")

    src_called, scripts_called = _write_script_receiver_package(
        tmp_path / "called", called_from_script=True)
    graph_called = validator.CallGraph.build(src_called, "demo")
    op_entries = entries + validator.script_called_symbols(graph_called, scripts_called, entries)
    dead_called = {s.node_id for s in graph_called.reachable(op_entries).dead_symbols()}
    assert "demo.widgets:Widget.spin" not in dead_called, (
        "a method called through a receiver a script's own import table "
        "cannot type must still count as reachable once its class is "
        "reached by a direct call"
    )

    src_uncalled, scripts_uncalled = _write_script_receiver_package(
        tmp_path / "uncalled", called_from_script=False)
    graph_uncalled = validator.CallGraph.build(src_uncalled, "demo")
    op_entries_u = entries + validator.script_called_symbols(graph_uncalled, scripts_uncalled, entries)
    dead_uncalled = {s.node_id for s in graph_uncalled.reachable(op_entries_u).dead_symbols()}
    assert "demo.widgets:Widget.spin" in dead_uncalled, (
        "a method nothing calls -- not even through an unresolved receiver -- "
        "must still be reported dead: the fallback matches a real call's "
        "bare name, it does not mark every method of a reached class live"
    )


def test_dead_flag_does_not_redden_the_build_for_a_script_only_caller(tmp_path, monkeypatch):
    """End-to-end proof through the actual CLI path ``main(["--dead"])`` uses
    -- the same path a human at a shell or this suite's own
    ``test_the_real_tree_has_no_dead_symbols_outside_the_shipped_baseline``
    runs -- not just the library call above.
    """
    baseline = tmp_path / "baseline.txt"       # absent: nothing pre-accepted
    src, scripts_dir = _write_script_called_package(tmp_path, called_from_script=True)
    monkeypatch.setattr(validator, "SRC", src)
    monkeypatch.setattr(validator, "PACKAGE", "demo")
    monkeypatch.setattr(validator, "ENTRY_POINTS", ("demo.app:main", "demo.app:build"))
    monkeypatch.setattr(validator, "DEAD_BASELINE_PATH", baseline)
    monkeypatch.setattr(validator, "SCRIPTS", scripts_dir)

    code = validator.main(["--dead"])
    assert code == 0, (
        "replay_helper's only caller is an operator script -- --dead must not "
        "fail the build over it"
    )


def test_script_only_reachability_does_not_leak_into_is_wired(tmp_path):
    """``--why`` (and every other check in this file) must keep the plain
    ``tbot.app``-only view. Folding script reachability into the ``reach``
    those use would make "called from a script" indistinguishable from
    "wired into the trading loop" -- a materially stronger claim than
    ``--dead``'s "an operator can run a path to this".

    A first version of this test built ``reach`` from the plain
    ``ENTRY_POINTS`` tuple, without ever calling ``script_called_symbols`` --
    so ``replay_helper`` was never in ``reached`` in the first place, and
    ``is_wired`` returning False proved nothing about a leak, because there
    was nothing this diff's own code did to leak (flagged as decorative by
    the merge-gate verifier, ``docs/audit/fix-REST3-25-verify.md`` section 2,
    item 3). This version builds ``reach`` the same way ``--dead`` does --
    ``entries + script_called_symbols(...)`` -- so ``replay_helper`` genuinely
    is one of the reachability pass's own roots, and confirms ``is_wired``
    still refuses it for lack of a resolvable call site inside ``src/tbot``.

    Mutation: in ``Reachability.is_wired``, drop the
    ``if proven and not self.incoming.get(target)`` guard (treat "present in
    ``self.reached``" alone as proof of wiring) -- and the assertion below
    fails, because ``replay_helper`` is in ``reached`` as one of
    ``op_entries``'s own roots and would then read WIRED with no real call
    site behind it at all.
    """
    entries = ("demo.app:main", "demo.app:build")
    src, scripts_dir = _write_script_called_package(tmp_path, called_from_script=True)
    graph = validator.CallGraph.build(src, "demo")
    op_entries = entries + validator.script_called_symbols(graph, scripts_dir, entries)
    reach = graph.reachable(op_entries)
    assert "demo.replay:replay_helper" in reach.reached, (
        "the fixture is broken: replay_helper must actually be reached "
        "through the script for this test to prove anything"
    )
    ok, detail = reach.is_wired("demo.replay:replay_helper")
    assert ok is False, (
        f"a symbol reached only as a script-derived entry point, with no "
        f"resolvable call site inside src/tbot, must not show as WIRED: "
        f"got {detail!r}"
    )


def test_a_function_referenced_only_from_a_test_file_stays_dead(tmp_path):
    """The counter-case round 3 flags explicitly: a function referenced only
    from a file under ``tests/``.

    Decision, stated here rather than left to be rediscovered: it does NOT
    count as reachable. A test imports a function to exercise it, which
    proves the function still behaves the way its docstring says -- it does
    not prove any operator path ever reaches it, the way running a script
    does. Counting a test import as a caller would make "add a unit test"
    indistinguishable from "wire this in", exactly the built-tested-never-
    called shape CLAUDE.md warns about. Only ``scripts/`` is ever scanned for
    extra entries; a ``tests/`` directory is never looked at here, regardless
    of what it imports.
    """
    src = tmp_path / "src"
    (src / "demo").mkdir(parents=True)
    (src / "demo" / "__init__.py").touch()
    (src / "demo" / "app.py").write_text(textwrap.dedent("""
        def main():
            return 1
        """))
    (src / "demo" / "tools.py").write_text(textwrap.dedent("""
        def exercised_only_by_a_test():
            return "a test calls this, nothing else does"
        """))
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_tools.py").write_text(textwrap.dedent("""
        from demo.tools import exercised_only_by_a_test


        def test_it():
            assert exercised_only_by_a_test() == "a test calls this, nothing else does"
        """))
    scripts_dir = tmp_path / "scripts"     # empty -- nothing here calls it either
    scripts_dir.mkdir()

    graph = validator.CallGraph.build(src, "demo")
    base = ("demo.app:main",)
    op_entries = base + validator.script_called_symbols(graph, scripts_dir, base)
    dead = {s.node_id for s in graph.reachable(op_entries).dead_symbols()}
    assert "demo.tools:exercised_only_by_a_test" in dead, (
        "a symbol referenced only from tests/ must still be reported dead -- "
        "scripts/ is scanned for extra entries, tests/ never is"
    )
