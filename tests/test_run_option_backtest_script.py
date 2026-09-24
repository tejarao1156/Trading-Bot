"""``scripts/run_option_backtest.py``: a non-test caller for the modelled
backtest engine, and the regression guard for the mistake that made one
necessary.

Finding 27 (2026-09-22 blind audit): ``run_backtest`` and ``sweep`` in
``tbot.research.option_backtest`` were built and covered by tests but had no
caller anywhere in ``src/`` or ``scripts/`` -- CLAUDE.md's "a component that is
built, tested and never called is not a feature." This script is that caller,
and the tests below run it end to end (not just import it) and then guard, by
grepping the tree the way the finding itself was produced, against it quietly
losing that status again.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "run_option_backtest.py"


def _load():
    spec = importlib.util.spec_from_file_location("run_option_backtest", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


runner = _load()


def _write_history(tmp_path, n=700, start=100.0, drift=0.005):
    import datetime as dt

    d0 = dt.date(2020, 1, 1)
    rows, px = [], start
    for i in range(n):
        px *= (1 + drift)
        rows.append({"t": (d0 + dt.timedelta(days=i)).isoformat(),
                     "o": px, "h": px * 1.01, "l": px * 0.99, "c": px})
    path = tmp_path / "tsla_daily.json"
    path.write_text(json.dumps(rows))
    return path


# ------------------------------------------------------------------ mechanics
def test_the_script_runs_a_real_backtest_and_prints_trades(tmp_path, capsys):
    """The script is the caller: it must actually invoke run_backtest, not
    just import the module, and its output must show that happened."""
    history = _write_history(tmp_path)
    code = runner.main(["--history", str(history), "--max-cost-share", "0.30"])
    out = capsys.readouterr().out
    assert code == 0
    assert "sessions" in out and "trades" in out
    assert "PROVENANCE: modelled" in out, (
        "modelled prices must never be quoted as recorded ones -- the banner "
        "is how that rule reaches an operator reading this script's output")


def test_the_script_can_run_a_sweep(tmp_path, capsys):
    history = _write_history(tmp_path)
    code = runner.main(["--history", str(history), "--sweep",
                        "--max-cost-share", "0.30"])
    out = capsys.readouterr().out
    assert code == 0
    assert "sweep:" in out and "corrected_alpha" in out


def test_a_missing_history_file_fails_closed_not_with_a_traceback(tmp_path, capsys):
    code = runner.main(["--history", str(tmp_path / "nope.json")])
    assert code == 1
    assert "no such file" in capsys.readouterr().err


def test_an_empty_history_file_fails_closed_not_with_a_traceback(tmp_path, capsys):
    path = tmp_path / "empty.json"
    path.write_text("[]")
    code = runner.main(["--history", str(path)])
    assert code == 1
    assert "non-empty" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Regression guard, named after the mistake finding 27 describes: the engine
# quietly losing every caller again.
# ---------------------------------------------------------------------------
_CALL_PATTERNS = (re.compile(r"\brun_backtest\s*\("), re.compile(r"\bsweep\s*\("))


def _non_test_callers(root: pathlib.Path, *, exclude: set[str]) -> list[str]:
    hits = []
    for base in (root / "src", root / "scripts"):
        for py in base.rglob("*.py"):
            if py.name in exclude:
                continue
            text = py.read_text()
            if any(p.search(text) for p in _CALL_PATTERNS):
                hits.append(str(py.relative_to(root)))
    return hits


def test_run_backtest_and_sweep_have_a_caller_outside_the_test_suite():
    """The exact defect finding 27 measured: `grep -rn run_backtest|sweep`
    over src/ and scripts/ found nothing but the two functions' own
    definitions. This asserts a caller exists outside option_backtest.py
    itself, so a future edit that deletes this script without adding another
    caller fails the build instead of silently reintroducing the gap."""
    callers = _non_test_callers(
        ROOT, exclude={"option_backtest.py", "backtest.py"})
    assert callers, (
        "run_backtest/sweep have no caller in src/ or scripts/ again -- "
        "either restore scripts/run_option_backtest.py or wire a different "
        "caller before calling finding 27 fixed"
    )
    assert "scripts/run_option_backtest.py" in callers


def test_backtester_still_has_no_caller_and_that_is_a_stated_decision():
    """The other half of finding 27. ``Backtester`` (backtest.py) is NOT wired
    in by this fix, deliberately: the real recorded-book replay
    (research/option_book_replay.py) already reuses ExitLadder rather than
    re-implementing the decide/fill machinery, by its own docstring, and
    adding Backtester as a second engine over the same snapshots would
    recreate the "two exit replays drift apart" defect this repository has
    already paid for once. See backtest.py's module docstring.

    This test exists so that fact stays checked rather than remembered: if a
    caller appears, this test starts failing and forces whoever added it to
    either update this test (Backtester is now wired in on purpose) or
    reconsider whether they just re-created the two-copies problem."""
    hits = []
    for base in (ROOT / "src", ROOT / "scripts"):
        for py in base.rglob("*.py"):
            if py.name == "backtest.py":
                continue
            if re.search(r"\bBacktester\s*\(", py.read_text()):
                hits.append(str(py.relative_to(ROOT)))
    assert hits == [], (
        f"Backtester now has a caller outside its own module: {hits!r}. "
        "Good, if deliberate -- update this test and backtest.py's module "
        "docstring to say so instead of leaving both stale."
    )
