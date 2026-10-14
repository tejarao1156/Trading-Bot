"""The drive's trigger and re-entry gap as they stood before the operator's 13 Oct 2026 request.

The shipped paper configuration fires the opening drive on a move of 0.15% from the open
(``opening_drive_move_threshold``, 0.0015) and re-enters after one minute
(``drive_refire_min_gap_min``, 1.0). A test whose subject is something else -- the drive's
window, the log, the refusal wording, a replay's boundary arithmetic at "0.30%", a recorded
entry decided under the old trigger -- was written against 0.30% and thirty minutes and would now
judge a different drive. Importing this module's fixture pins the two to what they were::

    from tests.legacy_drive_trigger import legacy_drive_trigger  # noqa: F401

The fixture is ``autouse``: importing the name into a test module is enough, and the pin lasts
exactly one test (its own ``MonkeyPatch.context``). Grep for ``legacy_drive_trigger`` to list
every such file. Do not reach for it in a new test: a new test states the trigger it means, or
reads the shipped default (``tests/test_drive_trigger.py`` covers what ships, and what prod
keeps).
"""
from __future__ import annotations

import pytest

from tbot.config import DEFAULTS

LEGACY_DRIVE_TRIGGER: dict = {"opening_drive_move_threshold": 0.0030,
                              "drive_refire_min_gap_min": 30.0}
"""Config keys that put the drive's trigger and re-entry gap back as they were; for a test that
builds its own dict."""


@pytest.fixture(autouse=True)
def legacy_drive_trigger():
    """Its own ``MonkeyPatch``, not the test's: a test that calls ``monkeypatch.undo()`` (the
    timing-arms replay tests do, to run the same book twice) must not undo the pin with it."""
    with pytest.MonkeyPatch.context() as mp:
        for key, value in LEGACY_DRIVE_TRIGGER.items():
            mp.setitem(DEFAULTS, key, value)
        yield
