"""Regressions for ``Checkpoint``: a failed save and a checkpoint that is not an object.

Both were found by the 2026-09-22 blind audit (W4 survivors 26 and 27).

* A save that failed after ``mkstemp`` returned False and left the temporary
  file behind. ``save_checkpoint`` runs every cycle, so on a full disk -- the
  likeliest cause of the failure -- each 60-second cycle added another orphan
  ``*.tmp`` to the data directory and made the full disk fuller.
* ``load`` returned any valid JSON as is. A checkpoint holding ``[1]`` came back
  as a list, and ``_supervised`` called ``prior.get(...)`` on it outside any
  handler: an AttributeError before the supervisor started, relaunched by
  launchd into the same crash, because only the loop rewrites the file.
"""

from __future__ import annotations

import errno
import json
import os
from types import SimpleNamespace

import pytest

from tbot.app import Application
from tbot.ops import supervisor as supervisor_mod
from tbot.ops.supervisor import Checkpoint


def _enospc(*_a, **_k):
    raise OSError(errno.ENOSPC, "No space left on device")


# ------------------------------------------------------------- failed save
@pytest.mark.parametrize("stage", ["replace", "fsync", "dump"])
def test_a_failed_checkpoint_save_leaves_no_orphan_tmp_file_on_a_full_disk(
        tmp_path, monkeypatch, stage):
    """Three failed saves must leave zero ``*.tmp`` files, not three."""
    c = Checkpoint(tmp_path / "checkpoint.json")
    if stage == "replace":
        monkeypatch.setattr(supervisor_mod.os, "replace", _enospc)
    elif stage == "fsync":
        monkeypatch.setattr(supervisor_mod.os, "fsync", _enospc)
    else:
        monkeypatch.setattr(supervisor_mod.json, "dump", _enospc)

    for _ in range(3):
        assert c.save({"cycles": 1}) is False, "a failed save still reports failure"

    assert list(tmp_path.glob("*.tmp")) == [], "every failed save removed its temp file"
    assert not c.path.exists(), "nothing half-written was published"


def test_a_failed_save_does_not_destroy_the_previous_good_checkpoint(tmp_path, monkeypatch):
    """The cleanup removes the temp file only, never the checkpoint it would replace."""
    c = Checkpoint(tmp_path / "checkpoint.json")
    assert c.save({"cycles": 41}) is True
    monkeypatch.setattr(supervisor_mod.os, "replace", _enospc)
    assert c.save({"cycles": 42}) is False
    monkeypatch.undo()
    assert c.load()["cycles"] == 41
    assert list(tmp_path.glob("*.tmp")) == []


def test_a_save_that_cannot_even_create_its_temp_file_is_still_not_fatal(tmp_path, monkeypatch):
    """mkstemp failing leaves no temp name to clean up; the guard must not trip on that."""
    c = Checkpoint(tmp_path / "checkpoint.json")
    monkeypatch.setattr(supervisor_mod.tempfile, "mkstemp", _enospc)
    assert c.save({"cycles": 1}) is False


def test_a_successful_save_is_unchanged_by_the_cleanup(tmp_path):
    """Requirement zero: the healthy path still publishes and leaves no temp file."""
    c = Checkpoint(tmp_path / "checkpoint.json")
    assert c.save({"cycles": 7}) is True
    assert json.loads(c.path.read_text())["cycles"] == 7
    assert list(tmp_path.glob("*.tmp")) == []
    assert os.listdir(tmp_path) == ["checkpoint.json"]


# ------------------------------------------------------ non-object checkpoint
@pytest.mark.parametrize("body", ["[1]", "7", '"x"', "null", "true", "[]"])
def test_a_checkpoint_that_is_valid_json_but_not_an_object_starts_fresh(tmp_path, body):
    p = tmp_path / "checkpoint.json"
    p.write_text(body)
    assert Checkpoint(p).load() == {}


@pytest.mark.parametrize("body", ["[1]", "7", '"x"'])
def test_a_non_object_checkpoint_does_not_crash_the_boot_path_that_reads_it(tmp_path, body):
    """The real consumer: ``Application.resume`` then ``prior.get`` in ``_supervised``.

    Exercised through the same two statements that crashed, so the test fails
    if ``load`` ever again hands back something without ``.get``.
    """
    p = tmp_path / "checkpoint.json"
    p.write_text(body)
    app = SimpleNamespace(checkpoint=Checkpoint(p))
    prior = Application.resume(app)
    if prior:
        prior.get("cycles", 0), prior.get("restarts", 0)
    assert prior == {}


def test_a_well_formed_checkpoint_still_resumes(tmp_path):
    """Requirement zero: the guard must not throw away a good checkpoint."""
    p = tmp_path / "checkpoint.json"
    c = Checkpoint(p)
    c.save({"cycles": 1234, "restarts": 3})
    prior = Application.resume(SimpleNamespace(checkpoint=c))
    assert prior["cycles"] == 1234 and prior["restarts"] == 3
