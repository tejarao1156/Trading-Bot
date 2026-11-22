"""LONG-TERM-ENTRY-READ, fix round of 22 Nov 2026, finding S4 of the review of row 16: a reporting process (``--status``,
``--lab``) builds no entry reader on purpose; its boot line said ERROR on every start."""
from __future__ import annotations

import ast
import logging
from pathlib import Path

import tbot.app as app_module
from tbot.config import load_config
from tbot.learning.long_term_entry_boot import report_long_term_entry_read


def test_a_reporting_process_logged_an_error_for_a_reader_it_never_builds(caplog):
    """``--status`` and ``--lab`` build with ``read_only=True``: the reader is not built, on purpose. The held read's
    own line says so at INFO; the entry read's said ERROR on every start of a reporting process."""
    paper = dict(load_config({}))
    with caplog.at_level(logging.INFO):
        lines = report_long_term_entry_read(paper, paper, {}, {}, reader_built=False, read_only=True)
    assert len(lines) == 1 and "reporting process" in lines[0], lines
    assert lines[0].startswith("long_term: entry read ON, read_resend."), lines[0]
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], "a reporting process logged an ERROR"
    # and a LIVE process with no reader is still an error
    with caplog.at_level(logging.ERROR):
        lines = report_long_term_entry_read(paper, paper, {}, {}, reader_built=False, read_only=False)
    assert len(lines) == 2 and "holds no in-cycle reader" in lines[1]


def test_build_never_told_the_entry_boot_line_this_is_a_reporting_process():
    tree = ast.parse(Path(app_module.__file__).read_text())
    build_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")
    calls = [n for n in ast.walk(build_fn) if isinstance(n, ast.Call)
             and getattr(n.func, "id", None) == "report_long_term_entry_read"]
    assert len(calls) == 1
    keywords = {k.arg: ast.unparse(k.value) for k in calls[0].keywords}
    assert keywords.get("read_only") == "read_only", keywords
