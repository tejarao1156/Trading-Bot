"""R17-SPAN-LIFT (plan item L1, 7 Dec 2026): the boot line, the Switches text, the place of the row in the evening comparison's change table and the call in ``build``.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import logging
import os
import pathlib

import pytest

from tbot.config import enforce_profile, load_config
from tbot.learning.long_term_entry_boot import report_long_term_r17_span_lift
from tbot.research import paper_changes as pc
from tests._r17_span_lift_support import KEY

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
PROD = {"TBOT_PROFILE": "prod"}


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def _line(config, built_in, rows, env, caplog) -> str:
    with caplog.at_level(logging.INFO):
        returned = report_long_term_r17_span_lift(config, built_in, rows, env)
    assert len(returned) == 1 and returned[0] in [r.getMessage() for r in caplog.records]
    assert f"{KEY}={config.get(KEY)!r}" in returned[0], returned[0]
    return returned[0]


def test_the_boot_never_said_the_spanning_lift(caplog):
    config = load_config(env={})
    on = _line(config, dict(config), {}, {}, caplog)
    assert on.startswith("long_term: R17 spanning lift ON"), on
    for words in ("F2", "sold the day it is bought", "14:00 ET", "deliveries", "FOMC", "calendar cannot answer", "Paper only",
                  f"set {KEY} to false and restart"):
        assert words in on, (words, on)
    caplog.clear()
    prod = enforce_profile(dict(config), dict(PROD))
    off = _line(prod, dict(config), {}, PROD, caplog)
    assert off.startswith("long_term: R17 spanning lift OFF") and "pinned to False by the prod profile" in off, off
    caplog.clear()
    row = _line({**config, KEY: False}, dict(config), {KEY: False}, {}, caplog)
    assert row.startswith("long_term: R17 spanning lift OFF") and "settings row" in row, row


@pytest.mark.parametrize("extra", [{"long_term_same_day_only": False}, {"earnings_blackout_mode": "full"}])
def test_the_boot_said_on_for_a_lift_the_rollback_rows_made_moot(caplog, extra):
    """With the same-day sale or the same-day mode off the reader says no, so the line says that the switch is on and the lift does not run."""
    config = {**load_config(env={}), **extra}
    line = _line(config, dict(config), {}, {}, caplog)
    assert line.startswith("long_term: R17 spanning lift ON, but it does not run"), line


def test_the_boot_report_raised_into_build():
    assert report_long_term_r17_span_lift(None, {}, {}, {}) == []   # type: ignore[arg-type]


def test_build_never_called_the_spanning_lift_boot_report():
    tree = ast.parse((SRC / "app.py").read_text())
    build = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")
    called = [n for n in ast.walk(build) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "report_long_term_r17_span_lift"]
    assert len(called) == 1, "build() must call the spanning lift's boot report once"


def test_the_switches_page_said_nothing_of_the_spanning_lift():
    from tbot.web.api import _SWITCH_WHAT

    text = _SWITCH_WHAT[KEY]
    for words in ("paper only", "long_term", "F2", "same-day", "14:00", "A prod profile always sets this switch to OFF", f"set the settings row {KEY} to false, and then restart"):
        assert words in text, (words, text)
    for sentence in text.split(". "):
        assert len(sentence.split()) <= 30, sentence


def _row() -> pc.PaperChange:
    return next(c for c in pc.PAPER_CHANGES if c.id == "long-term-r17-span-lift")


def test_the_change_table_had_no_row_for_the_spanning_lift():
    row = _row()
    assert row.kind == "setting+build" and row.keys == {KEY: (False, True)} and row.measure == "lots_per_session"
    assert "Yes, no blocking" in row.his_words and KEY in row.kill and "restart" in row.kill
    if row.pending:
        assert row.commit is None and row.written_at == pc.PENDING_WRITTEN_AT, "built, not live: a pending row carries the placeholder instant and no commit"
        assert pc.derive_live_from(row, [dt.datetime(2026, 12, 20, 6, 0, tzinfo=dt.UTC)]) is None, "a pending row was called live by a start row"
    else:       # the go-live commit sets the real instant and the commit and clears the flag (the F2 gate's row did the same)
        assert row.commit and row.written_at != pc.PENDING_WRITTEN_AT, "a row that is not pending carries the placeholder instant or no commit"


def test_a_pending_spanning_lift_row_was_called_listed_by_the_unlisted_check():
    """While the row is pending its setting value is read by nothing: the check for an unlisted paper change must not take its key as the last listed value."""
    if not _row().pending:
        pytest.skip("the row is live: its value is a listed value now")
    assert KEY not in pc._last_listed_values(pc.PAPER_CHANGES)


def test_the_spanning_lift_row_changed_another_rows_period():
    """Adding the row moved no live row: the others keep their ids, order and instants."""
    ids = [c.id for c in pc.PAPER_CHANGES]
    # 7 Dec 2026 (the Tesla chart, fix round 1): the chart's pending row `tsla-chart` is appended after this row, so the row is checked by its place beside the F2 gate's
    assert ids[ids.index("long-term-r17-span-lift") - 1] == "long-term-f2-gate" and ids[-1] in ("long-term-r17-span-lift", "tsla-chart")
    f2 = next(c for c in pc.PAPER_CHANGES if c.id == "long-term-f2-gate")
    assert dataclasses.replace(f2).written_at == dt.datetime(2026, 12, 7, 6, 16, 0, tzinfo=pc.ET)
