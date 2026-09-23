"""The dashboard's own map of its writers was wrong in both directions.

BLIND-RUN-BCD-W5 survivors 5 and 16.

* ``DashboardState.trigger_outcomes`` was read by ``/api/watchlist`` on every
  request and assigned by nothing anywhere -- a declared input with no writer,
  which is this repository's "built, tested and never called" rule seen from
  the reader's side (survivor 5).
* The docstrings on ``venue_status``, ``protection``, ``publish_cycle``,
  ``_view`` and ``_capture_view`` said "Nothing writes it", "has no caller
  yet" and "stays None for the life of the process" -- while ``app.py``
  assigned all three every cycle. Anyone tracing the dashboard's wiring from
  the reader side was told to look for a writer that did not exist
  (survivor 16).

Both are guarded against ``app.py`` itself, so the claim and the code cannot
drift apart again without this failing.
"""
import ast
import pathlib
import re

from tbot.web.api import DashboardState

ROOT = pathlib.Path(__file__).resolve().parents[1]
API = (ROOT / "src/tbot/web/api.py").read_text()
SRC = ROOT / "src"


def _assigned_anywhere(attr: str) -> bool:
    """Whether any module in src assigns ``<something>.<attr> = ...``."""
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            targets = (node.targets if isinstance(node, ast.Assign)
                       else [node.target] if isinstance(node, ast.AnnAssign | ast.AugAssign)
                       else [])
            for t in targets:
                if isinstance(t, ast.Attribute) and t.attr == attr:
                    return True
    return False


def test_trigger_outcomes_was_declared_read_and_written_by_nothing():
    fields = DashboardState.__dataclass_fields__
    if "trigger_outcomes" in fields:
        assert _assigned_anywhere("trigger_outcomes"), (
            "DashboardState.trigger_outcomes is declared and read with no "
            "writer anywhere in src")


# The claims, and the statement in app.py that makes each one false.
CLAIMS = {
    "venue_status": (r"self\.dashboard\.venue_status\s*=",
                     ("**Nothing writes it.**",)),
    "protection": (r"self\.dashboard\.protection\s*=",
                   ("Nothing in the API writes it. The edit that fills it",
                    "declared with no\n    writer")),
    "publish_cycle": (r"self\.dashboard\.publish_cycle\(",
                      ("it has no caller\n        yet", "has no caller yet",
                       "still waiting for its one\n    caller",
                       "stays ``None`` for the\n    life of the process")),
}


def test_a_docstring_said_nothing_writes_a_field_the_loop_writes_every_cycle():
    app = (SRC / "tbot/app.py").read_text()
    stale = []
    for name, (writer, phrases) in CLAIMS.items():
        assert re.search(writer, app), f"the writer for {name} is gone from app.py"
        for phrase in phrases:
            if phrase in API:
                stale.append(f"{name}: {phrase!r}")
    assert not stale, (
        "api.py still tells a reader these have no writer, and app.py writes "
        f"each of them: {stale}")


def test_the_docstrings_name_the_writer_that_does_exist():
    """The rewrite has to say where the writer is, not merely stop lying."""
    for needle in ("app.TradingLoop.run_once", "self.dashboard.publish_cycle",
                   "self.dashboard.protection = self.engine.protection_readings()",
                   "self.dashboard.venue_status = "):
        assert needle in API, f"no docstring names {needle!r}"
