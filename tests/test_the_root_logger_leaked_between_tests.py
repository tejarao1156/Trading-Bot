"""A test that configured logging changed what the next test printed (TEST-HYGIENE-3).

**The mistake, measured on 14 Oct 2026** by the FINAL-DELTA verifier, reproduced here on the
exact pair. ``tests/test_the_observability_tables_had_no_writer.py::
test_the_account_reading_is_visible_to_an_operator`` calls ``app.build`` under ``capsys``;
``build`` runs ``configure_logging()`` = ``logging.basicConfig(force=True)``, which binds a ROOT
``StreamHandler`` to that test's own stderr; the stream is closed at teardown and the handler
stays on the root logger. Every later test that logged a record then hit a handler that raised on
a closed stream, and ``logging.Handler.handleError`` printed the traceback WITH ITS CHAINED
EXCEPTION. In ``tests/test_the_quote_reader_leaked_its_key_and_redialled_a_dead_host.py::
test_every_failed_quote_request_wrote_the_data_app_key_to_stdout`` the quote reader logs its
already-redacted WARNING from inside an ``except`` block, and the exception being handled is
the one text the test itself injected its sentinel key into. The test about a key leak failed
because a different file left a handler behind, in an order only the alphabet chose, on base and
on head alike.

The fix is ``_a_test_leaves_the_root_logger_as_it_found_it`` in ``tests/conftest.py``: every test
starts with the root logger it found and leaves it that way. This file holds that fixture to
account in three ways:

* end to end, in a nested pytest run on a copy of the real ``conftest.py`` (the pattern of
  ``test_a_test_reached_a_third_party_host``): a polluter test that does what ``build`` does, then
  the victim that logs from inside an ``except`` block, then a second polluter that changes the
  other knobs, then a victim that checks each of them. The same inner file is run a second time
  with the fixture overridden by one that does nothing, and there the victims fail: the inner
  file has teeth, and the real fixture is what makes it pass;
* directly, on :func:`tests.conftest.root_logger_restored`, including that pytest's own capture
  handlers are never re-added.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import io
import logging
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from tests.conftest import root_logger_restored
from tests.offline_support import load_tolerant_timeout

REPO = Path(__file__).resolve().parents[1]

_INNER = '''
import logging
import pytest

SENTINEL = "APPKEY-SENTINEL-7Q2"
BASE_LEVEL = logging.getLogger().level


def _owned_by_pytest(handler):
    return type(handler).__module__.startswith("_pytest")


def test_1_a_build_under_capsys_left_a_root_handler_on_a_stream_that_closes(capsys):
    # exactly what app.build does through configure_logging(): the root handler is bound to
    # THIS test's stderr, which the capture closes when the test ends
    logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)


def test_2_the_quote_reader_logged_inside_an_except_block(capsys):
    # the quote reader's already-redacted WARNING, from inside the block that handles the
    # vendor's error, which echoes the key: handleError prints the chained exception
    try:
        raise RuntimeError(f"Failed to resolve key={SENTINEL}")
    except RuntimeError:
        logging.getLogger("tbot.inner").warning("snapshot failed (key=<redacted>)")
    seen = capsys.readouterr()
    assert SENTINEL not in seen.out + seen.err, seen.err[-600:]


def test_3_a_test_changed_the_other_root_logger_settings():
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.propagate = False
    logging.raiseExceptions = False
    root.addHandler(logging.NullHandler())


def test_4_the_next_test_found_the_root_logger_as_the_last_one_changed_it():
    root = logging.getLogger()
    assert [h for h in root.handlers if not _owned_by_pytest(h)] == [], root.handlers
    assert root.level == BASE_LEVEL, (root.level, BASE_LEVEL)
    assert root.propagate is True
    assert logging.raiseExceptions is True
'''

_NO_RESTORE = '''
import pytest


@pytest.fixture(autouse=True)
def _a_test_leaves_the_root_logger_as_it_found_it():
    yield                                   # the fixture of conftest.py, doing nothing
'''


def _run_inner(tmp_path: Path, source: str) -> dict[str, str]:
    root = tmp_path / "inner"
    tests = root / "tests"
    tests.mkdir(parents=True)
    # `pythonpath` in the ini, not PYTHONPATH: this checkout's path contains ':'.
    (root / "pytest.ini").write_text(f"[pytest]\npythonpath = {REPO / 'src'}\n")
    (tests / "conftest.py").write_text((REPO / "tests" / "conftest.py").read_text())
    (tests / "test_inner.py").write_text(source)
    report = tmp_path / "inner.xml"
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path),
           "TBOT_DATA_DIR": str(tmp_path / "data")}
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider",
         f"--junitxml={report}", "--rootdir", str(root), str(tests)],
        cwd=str(root), env=env, capture_output=True, text=True,
        timeout=load_tolerant_timeout(300))
    assert report.exists(), (run.stdout[-3000:], run.stderr[-3000:])
    outcomes: dict[str, str] = {}
    for case in ET.parse(report).getroot().iter("testcase"):
        kinds = [c.tag for c in case if c.tag in ("failure", "error", "skipped")]
        outcomes[case.get("name")] = kinds[0] if kinds else "passed"
    return outcomes


def test_the_root_logger_a_test_configured_reached_the_next_test(tmp_path):
    """The named regression, end to end, on the real ``conftest.py``.

    With the fixture, a test that bound the root handler to a stream that then closed (1), and
    one that changed the level, propagation, ``raiseExceptions`` and added a handler (3), leave
    nothing behind: the victim that logs from inside an ``except`` block prints no chained
    exception with the key in it (2), and the root logger is as the module found it (4).
    Without the fixture (the same inner file with it overridden by one that does nothing) the
    victims FAIL, which is what makes the passing run mean something."""
    with_it = _run_inner(tmp_path / "real", _INNER)
    assert with_it == {
        "test_1_a_build_under_capsys_left_a_root_handler_on_a_stream_that_closes": "passed",
        "test_2_the_quote_reader_logged_inside_an_except_block": "passed",
        "test_3_a_test_changed_the_other_root_logger_settings": "passed",
        "test_4_the_next_test_found_the_root_logger_as_the_last_one_changed_it": "passed",
    }, with_it

    without = _run_inner(tmp_path / "overridden", _INNER + _NO_RESTORE)
    assert without["test_2_the_quote_reader_logged_inside_an_except_block"] == "failure", (
        "the symptom did not reproduce without the restore: the inner file proves nothing",
        without)
    assert without["test_4_the_next_test_found_the_root_logger_as_the_last_one_changed_it"] \
        == "failure", without


class _PytestsHandler(logging.Handler):
    """Stands in for ``_pytest.logging.LogCaptureHandler``: judged by the module, as the fixture does."""

    __module__ = "_pytest.logging"

    def emit(self, record):
        pass


def test_the_restore_did_not_put_back_what_a_test_changed():
    """Direct: enter, change every setting the restore promises, leave, compare. A handler
    that was there on entry and was taken off (``force=True`` does that) comes back; one
    added inside goes (and is closed); level, propagation and ``raiseExceptions`` return."""
    root = logging.getLogger()
    found = logging.NullHandler()
    root.addHandler(found)
    level, propagate, raising = root.level, root.propagate, logging.raiseExceptions
    stale = logging.StreamHandler(io.StringIO())
    try:
        with root_logger_restored() as yielded:
            assert yielded is root
            root.removeHandler(found)
            root.addHandler(stale)
            root.setLevel(logging.DEBUG if level != logging.DEBUG else logging.ERROR)
            root.propagate = not propagate
            logging.raiseExceptions = not raising
        assert found in root.handlers, "a handler taken off inside the block stayed off"
        assert stale not in root.handlers, "a handler added inside the block stayed on"
        assert root.level == level
        assert root.propagate is propagate
        assert logging.raiseExceptions is raising
    finally:
        for handler in (found, stale):
            root.removeHandler(handler)
        root.setLevel(level)
        root.propagate = propagate
        logging.raiseExceptions = raising


def test_the_restore_re_added_a_capture_handler_pytest_had_already_removed():
    """pytest attaches its handlers to the root logger at the start of each phase of each test
    and removes them at the end of it. A restore that put back what the SETUP phase saw would
    leave the setup phase's handler on the root logger for every later test; one that removed
    what it found would take the CURRENT phase's handler off. Neither is allowed: a handler of
    pytest's is never re-added and never removed."""
    root = logging.getLogger()
    earlier_phase = _PytestsHandler()
    root.addHandler(earlier_phase)
    this_phase = _PytestsHandler()
    try:
        with root_logger_restored():
            root.removeHandler(earlier_phase)           # `force=True` took it off
            root.addHandler(this_phase)                 # the next phase's own handler arrives
        assert earlier_phase not in root.handlers, (
            "pytest's handler from an earlier phase was put back on the root logger")
        assert this_phase in root.handlers, "pytest's handler for the running phase was removed"
    finally:
        root.removeHandler(earlier_phase)
        root.removeHandler(this_phase)
