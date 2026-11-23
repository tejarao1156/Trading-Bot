"""The suite never sets an immutable file flag (LEARNING-ARCHIVE, 22 Nov 2026).

The archive locks every version file with mode 0444 and the macOS flag ``uchg`` when the run is not a dry run
(``tbot.ops.state_archive``). A flagged file survives ``rm`` and ``shutil.rmtree``, so one test that did it in a temporary folder would
leave immutable litter behind. This autouse fixture replaces the one function that sets a flag with a recorder (the test sees what
WOULD have been flagged through ``archive_flag_calls``) so no test of the suite can leave a flag. A test that needs the real flag asks for
the fixture ``real_archive_flags``: it puts the real function back and clears every flag under the folders it names when the test ends.

Imported into ``tests/conftest.py`` by one tolerant import block (the same pattern as the data-dir guard).
"""
from __future__ import annotations

import contextlib
import os
from pathlib import Path

import pytest

try:                                          # a nested pytest in a scratch tree has no such module
    import tbot.ops.state_archive as _state_archive

    _REAL_SET_USER_FLAGS = _state_archive._set_user_flags
except ImportError:                           # pragma: no cover
    _state_archive = None
    _REAL_SET_USER_FLAGS = None


@pytest.fixture(autouse=True)
def _archive_flag_stub(monkeypatch):
    """Every flag the archive would set is recorded, and none is set."""
    calls: list[tuple[str, int]] = []
    if _state_archive is None:
        yield calls
        return

    def record(path, flags):
        calls.append((str(path), int(flags)))
        return True

    monkeypatch.setattr(_state_archive, "_set_user_flags", record)
    yield calls


@pytest.fixture
def archive_flag_calls(_archive_flag_stub) -> list[tuple[str, int]]:
    """The (path, flags) pairs the archive tried to set in this test (none was set)."""
    return _archive_flag_stub


@pytest.fixture
def real_archive_flags(monkeypatch, _archive_flag_stub):
    """Put the real flag function back for one test. Returns ``track(folder)``; at the end every flag under each tracked folder is
    cleared, so the temporary folder can be removed. Skips where the filesystem has no flags."""
    if _state_archive is None or not hasattr(os, "chflags"):
        pytest.skip("this filesystem has no file flags")
    monkeypatch.setattr(_state_archive, "_set_user_flags", _REAL_SET_USER_FLAGS)
    folders: list[Path] = []

    def track(folder: Path) -> Path:
        folders.append(Path(folder))
        return Path(folder)

    yield track
    for folder in folders:
        if not folder.exists():
            continue
        for path in [*folder.rglob("*"), folder]:
            with contextlib.suppress(OSError):
                os.chflags(path, 0)
