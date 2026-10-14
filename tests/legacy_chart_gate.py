"""The drive as it stood before the chart gate and the one-sided re-fire (13 Oct 2026).

The shipped paper configuration reads the five-minute chart before the drive buys
(``chart_gate_enabled``, True) and treats a fade toward the open as no new signal
(``drive_refire_directional``, True). A test whose subject is something else -- the window, the
log, the money gate, the bar source, a refusal's wording -- was written against a drive that did
neither, hands the drive no chart at all, and would now be refused for want of one. Importing
this module's fixture pins those two defaults to what they were::

    from tests.legacy_chart_gate import legacy_no_chart_gate  # noqa: F401

The fixture is ``autouse``: importing the name into a test module is enough, and the pin lasts
exactly one test (``monkeypatch.setitem``). Grep for ``legacy_no_chart_gate`` to list every such
file. Do not reach for it in a new test: a new test states the gate it means, or reads the
shipped default (``tests/test_chart_gate.py`` and ``tests/test_chart_gate_refire.py`` cover what
ships, and what prod keeps).
"""
from __future__ import annotations

import pytest

from tbot.config import DEFAULTS

LEGACY_NO_CHART_GATE: dict = {"chart_gate_enabled": False, "drive_refire_directional": False}
"""Config keys that put the drive back as it was; for a test that builds its own dict."""


@pytest.fixture(autouse=True)
def legacy_no_chart_gate(monkeypatch):
    for key, value in LEGACY_NO_CHART_GATE.items():
        monkeypatch.setitem(DEFAULTS, key, value)
