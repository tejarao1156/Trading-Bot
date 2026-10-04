"""The real-money switch and its live credential names never leak into a test
from the operator's own shell.

RM-A round 2 (docs/audit/fix-RM-A-round2-required.md item 5): the independent
verifier confirmed by hand -- with TBOT_MONEY=real, TBOT_ALLOW_REAL_MONEY=1,
WEBULL_APP_KEY_LIVE=fake and WEBULL_FOO_LIVE=fake exported in the shell -- that
``tests/conftest.py``'s ``blank_real_money_switch`` blanks every one of them,
and that after the autouse fixture's body was replaced with ``pass``, every
existing test in ``test_money.py`` (and ``test_webull_chain_suite_isolation.py``)
still passed. None of those tests reads the ambient environment; they all pass
their own explicit ``host_env`` mapping into ``money_mode``/
``load_live_credentials``, so none of them can ever notice the blanking
fixture being deleted, renamed, or reduced to a no-op. This is the guard the
verifier's own probe demonstrated the gap for: a separate pytest process,
launched with those names already set (an operator-shaped shell, exactly the
scenario ``test_webull_chain_suite_isolation.py::
test_collecting_the_suite_armed_a_production_webull_reader`` uses for the
analogous WEBULL_DATA_* blanking), proves the suite still sees every one of
them blank and that ``money_mode()`` -- called with no mapping, i.e. against
``os.environ`` itself -- reads PAPER.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import xml.etree.ElementTree as ET

from tests.offline_support import load_tolerant_timeout

REPO = pathlib.Path(__file__).resolve().parents[1]

_INNER_TEST = '''\
import os

from tbot.money import MoneyMode, money_mode


def test_the_operators_shell_did_not_reach_this_test():
    for name in ("TBOT_MONEY", "TBOT_ALLOW_REAL_MONEY",
                 "WEBULL_APP_KEY_LIVE", "WEBULL_FOO_LIVE"):
        assert os.environ.get(name) == "", f"{name}={os.environ.get(name)!r}"
    assert money_mode() is MoneyMode.PAPER
'''


def test_a_live_money_name_leaked_into_the_test_run(tmp_path):
    """Named after the mistake this guards against: nothing in
    ``test_money.py`` would notice ``blank_real_money_switch`` being deleted,
    because every test there passes its own ``host_env``. Only a probe run
    under an operator-shaped shell -- TBOT_MONEY, TBOT_ALLOW_REAL_MONEY and
    two ``_LIVE``-suffixed credential names, already set before pytest starts
    -- would notice."""
    root = tmp_path / "inner"
    tests = root / "tests"
    tests.mkdir(parents=True)
    # `pythonpath` in the ini, not PYTHONPATH: this checkout's path contains
    # ':', which PYTHONPATH would split, silently importing another
    # checkout's `tbot` instead of the code under test (the same reason
    # test_webull_chain_suite_isolation.py's analogous test does this).
    (root / "pytest.ini").write_text(
        f"[pytest]\npythonpath = {REPO / 'src'}\n")
    (tests / "conftest.py").write_text(
        (REPO / "tests" / "conftest.py").read_text())
    (tests / "test_inner.py").write_text(_INNER_TEST)
    report = tmp_path / "inner.xml"

    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "TBOT_DATA_DIR": str(tmp_path / "data"),
        # The operator-shaped shell this test is about: a live desk's own
        # switch and credential names, set before pytest ever starts.
        "TBOT_MONEY": "real",
        "TBOT_ALLOW_REAL_MONEY": "1",
        "WEBULL_APP_KEY_LIVE": "fake-live-key-not-real",
        "WEBULL_FOO_LIVE": "fake-other-live-not-real",
    }
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly",
         "-p", "no:cacheprovider", f"--junitxml={report}", "--rootdir",
         str(root), str(tests)],
        cwd=str(root), env=env, capture_output=True, text=True, timeout=load_tolerant_timeout(300))
    assert report.exists(), (run.stdout[-3000:], run.stderr[-3000:])

    root_node = ET.parse(report).getroot()
    case = next(iter(root_node.iter("testcase")), None)
    assert case is not None, run.stdout[-3000:]
    failure = case.find("failure")
    error = case.find("error")
    assert failure is None and error is None, (
        "a live money name reached a test despite the conftest blanking: "
        f"{(failure if failure is not None else error).text}")
