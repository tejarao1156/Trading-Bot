"""W3 delta verify 1, note on S8 (28 Nov 2026): the rule review's live stamp read a dry-run start as the boot that loaded a change.

THE MISTAKE. Since W3's S8 a ``--once`` or ``--dry-run`` start (or a blue-green candidate) writes its first ladder row ending ``; dry_run`` (``build_id.mark_dry_run``): that
process loaded the code of its checkout and placed nothing, and the LIVE bot is not restarted by it. ``eod_review.load_process_starts`` read every ``process start;`` row, so
``rule_review._first_start_after`` (the review's "live" stamp of a shadow step: ``reconcile_live``) took the first start after a write to be the dry-run one and stamped the step
live at an instant when the bot still ran the old settings. ``paper_changes`` and the arms table already read the mark (``parse_start_reason(...).dry_run``). The docstring of
``build_id`` said "the reader of the start rows ignores it": true of those two readers only.

Every test is named after the mistake. In-memory ledgers; nothing is written outside the process.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from tbot.research import eod_review as er
from tbot.research import rule_review as rr
from tbot.storage.health_log import record_capability_event

LIVE_TOKEN = "; build 9911e0e6 code 57811dff10b0"
T0 = dt.datetime(2026, 11, 28, 8, 0, tzinfo=dt.UTC)


def _ledger(*rows: tuple[dt.datetime, str]) -> sqlite3.Connection:
    from tbot.storage.db import migrate

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    migrate(conn)
    for when, reason in rows:
        assert record_capability_event(conn, when, "L4", reason) is True
    return conn


def _at(hours: float) -> dt.datetime:
    return T0 + dt.timedelta(hours=hours)


@pytest.mark.parametrize("dry_reason", [
    "process start; all observed sources healthy" + LIVE_TOKEN + "; dry_run",
    "process start; all observed sources healthy; build unknown code unknown; dry_run",
    "process start; all observed sources healthy; dry_run",
], ids=["with_a_build_token", "with_an_unknown_build", "with_no_build_token"])
def test_a_dry_run_start_was_read_as_the_live_boot(dry_reason):
    """A dry-run start between a write and the real restart is not a start of the live bot: the reader gives the live one only."""
    conn = _ledger((_at(1), dry_reason), (_at(20), "process start; all observed sources healthy" + LIVE_TOKEN))
    assert er.load_process_starts(conn, T0 - dt.timedelta(days=1)) == [_at(20)]


def test_the_live_stamp_of_a_step_was_a_dry_run_start():
    """Through the review's own function: a step written at hour 0, a dry-run start at hour 1 and the live restart at hour 20 (the 06:00 ET restart of the next trading day).
    The step went live at hour 20."""
    conn = _ledger((_at(1), "process start; all observed sources healthy" + LIVE_TOKEN + "; dry_run"),
                    (_at(20), "process start; all observed sources healthy" + LIVE_TOKEN))
    starts = er.load_process_starts(conn, T0 - dt.timedelta(days=1))
    first, source = rr._first_start_after(T0, _at(30), starts)
    assert first == _at(20), f"the step was stamped live at {first}"
    assert source.startswith("recorded"), source


def test_a_ledger_with_only_dry_run_starts_was_read_as_a_start_record():
    """With nothing but dry-run rows after the write there is no durable record of a live start: the reader says none, so the review falls back to its stated
    assumption (the next scheduled restart, or the lock file's time when earlier) and says it is assumed."""
    conn = _ledger((_at(1), "process start; all observed sources healthy" + LIVE_TOKEN + "; dry_run"))
    starts = er.load_process_starts(conn, T0 - dt.timedelta(days=1))
    assert starts == []
    first, source = rr._first_start_after(T0, _at(30), starts)
    assert first is not None and "no durable record" in source and "assumed" in source, (first, source)


def test_a_start_with_no_token_and_a_live_token_were_dropped():
    """What must NOT be dropped: a start before E2 (no token), a live start with a token, and a row whose reason merely contains the word dry_run before the mark.
    Only a row that ENDS ``; dry_run`` (the mark) is a dry run."""
    conn = _ledger((_at(1), "process start; all observed sources healthy"),
                    (_at(2), "process start; all observed sources healthy" + LIVE_TOKEN),
                    (_at(3), "process start; a source named dry_run is impaired" + LIVE_TOKEN))
    assert er.load_process_starts(conn, T0 - dt.timedelta(days=1)) == [_at(1), _at(2), _at(3)]


def test_the_dry_run_filter_read_an_unreadable_row_as_a_dry_run():
    """A row the parser cannot place is a live start (unknown is not a dry run: dropping it would hide a real restart and the review would date a step to a later boot)."""
    conn = _ledger((_at(1), "process start; "), (_at(2), "process start; ; build zz code ??"))
    assert er.load_process_starts(conn, T0 - dt.timedelta(days=1)) == [_at(1), _at(2)]


def test_the_dry_run_filter_changed_what_the_other_start_reader_sees():
    """The arms table's own reader (`_load_starts`, which carries the dry flag for the table to decide) is unchanged: it still returns the dry-run row, marked."""
    import importlib.util
    import pathlib

    script = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "daily_rule_review.py"
    spec = importlib.util.spec_from_file_location("daily_rule_review_dry", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    conn = _ledger((_at(1), "process start; all observed sources healthy" + LIVE_TOKEN + "; dry_run"),
                    (_at(20), "process start; all observed sources healthy" + LIVE_TOKEN))
    starts = module._load_starts(conn, T0 - dt.timedelta(days=1))
    assert [(s.dry_run) for s in starts] == [True, False], starts


def test_the_review_pattern_for_a_dry_run_start_drifted_from_the_writers_mark():
    """`eod_review` cannot import `tbot.ops.build_id` (the W3 entry says that only `app.py` does), so its pattern for the mark is its own. It must agree with
    `build_id.parse_start_reason(...).dry_run` on every text the writer produces: each first-row reason is ``process start; <ladder reason><token>`` and the token is
    ``build_token(...)`` or ``mark_dry_run(...)``."""
    import itertools

    from tbot.ops import build_id as bid

    builds = [bid.Build("a" * 40, "base_tsla", None, "0123456789ab", 280), bid.Build(None, None, "no .git folder", None, 0), bid.Build("b" * 40, None, None, "cafebabecafe", 3)]
    tokens = []
    for build, dry in itertools.product(builds, (False, True)):
        tokens.append(bid.build_token(build, dry_run=dry))
    tokens += [bid.mark_dry_run("", True), bid.mark_dry_run("", False), bid.mark_dry_run("; build 9911e0e6 code 57811dff10b0; dry_run", True)]
    ladder_reasons = ["all observed sources healthy", "a source is impaired", "market closed", "a source named dry_run is impaired", "dry_run", ""]
    seen_dry = seen_live = 0
    for token, reason in itertools.product(tokens, ladder_reasons):
        text = f"process start; {reason}{token}"
        parsed = bid.parse_start_reason(text).dry_run
        assert (er._DRY_RUN_START.search(text) is not None) is parsed, f"the review and the writer disagree on {text!r}: review {not parsed}, writer {parsed}"
        seen_dry += parsed
        seen_live += not parsed
    assert seen_dry >= 10 and seen_live >= 10, (seen_dry, seen_live)
