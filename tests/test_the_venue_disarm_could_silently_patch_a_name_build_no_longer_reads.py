"""The suite's venue disarm could stop disarming without a sound.

``tests/conftest.py`` forces ``tbot.app._WEBULL_ARMED_AT_START`` to False
before every test, because that flag is computed at import from the shell's
environment and the operator's ``.env`` on this machine arms a real Webull
account. It did so with ``monkeypatch.setattr(..., raising=False)``, which on a
missing attribute creates a new one and returns quietly. A rename of the flag
in ``app.py`` would therefore have left the fixture patching a name nothing
reads, while ``build`` read the renamed flag -- True in an armed shell -- and
constructed a live client. Latent, not observed: no such rename exists. But the
whole value of an isolation guard is that it fails loudly when it stops
isolating, and this one could not.

Two halves, because either can drift alone: the disarm must refuse a name that
is not there, and the name it sets must be the one ``build`` passes to the
venue gate.
"""
import inspect

import pytest

import tbot.app
from tests.conftest import disarm_the_venue


def test_the_venue_disarm_could_silently_patch_a_name_build_no_longer_reads(
        monkeypatch):
    """Simulate the rename: take the flag away, then run the suite's disarm.

    With ``raising=False`` the disarm invents the attribute and the test sees
    no error; that is the defect. It must raise, so a rename breaks every test
    at setup instead of arming the venue under them.
    """
    monkeypatch.delattr(tbot.app, "_WEBULL_ARMED_AT_START")
    probe = pytest.MonkeyPatch()
    try:
        with pytest.raises(AttributeError):
            disarm_the_venue(probe)
    finally:
        probe.undo()
    assert not hasattr(tbot.app, "_WEBULL_ARMED_AT_START"), (
        "the disarm created the attribute it was meant to overwrite")


def test_the_flag_the_suite_disarms_is_the_one_build_arms_the_venue_with():
    """The other half: ``build`` reads this exact name when it asks for a venue.

    If ``build`` stopped reading it -- a new gate, a local recomputed from
    ``os.environ`` -- the disarm would still succeed and still guard nothing.
    """
    source = inspect.getsource(tbot.app.build)
    assert "armed=_WEBULL_ARMED_AT_START" in source
    assert tbot.app._WEBULL_ARMED_AT_START is False
