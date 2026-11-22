"""No test writes into the live bot's data folder (DATA-DIR, 21 Nov 2026; widens the W2-RECORDS PD-2 guard).

N5 of the second verification of W2-RECORDS: a file `big_moves_nightly.json` appeared in the LIVE `~/.trading-bot/` at
14:29 ET on 21 Nov, written by a test. The PD-2 guard in `tests/conftest.py` wraps that ONE writer. The data folder has many
writers (the three nightly gates, `LearningLoop._write_atomically`, `Calibration.save`, the lab journal, the JSON logs ...),
and `config.DEFAULTS["data_dir"]` IS the live folder, so any test that builds a configuration with `load_config(env={})`
and runs a step that writes state is one line from this mistake. A wrapper per writer is the reactive pattern that produced
N5.

This module interposes on the Python-level WRITE calls instead and refuses any whose target resolves under the real data
folder. The refusal is recorded and the test FAILS at teardown naming the call and the path (the write itself is refused,
so the live folder is never touched). Autouse, imported into `tests/conftest.py` by one line.

What it patches: ``builtins.open`` and ``io.open`` (write, append, exclusive and update modes), ``os.open`` (write or create
flags: this is what ``tempfile.mkstemp`` calls), ``os.replace`` and ``os.rename`` (either end), ``os.mkdir`` (so
``os.makedirs`` and ``Path.mkdir``), and ``sqlite3.connect`` (a path under the real folder, unless the URI says
``mode=ro``: the live ledger is read that way by a few tests). Reads are never refused.

What it cannot see, said plainly: writers in C (pyarrow's parquet writer for the option book, whose folder is
``<data_dir>/parquet``), a write through an already-open connection, and a test that patches ``builtins.open`` itself. The
cure that needs no net is a test that never uses the real folder (a temporary ``data_dir``): see the cycle tests of map
item M3-7.

The real folder is taken from the password database, not from ``HOME`` (a test, or a guarded run, may set ``HOME`` to a
temporary folder). ``TBOT_GUARD_EXTRA_PROTECTED_DIRS`` adds folders to protect (the audit mode described there). ``_real_data_dir_for_guard`` is a fixture so the guard's own test can point it at a pretend folder.
"""
from __future__ import annotations

import builtins
import errno
import io
import os
import sqlite3
import urllib.parse
from pathlib import Path

import pytest

__all__ = ["_no_test_writes_under_the_real_data_dir", "_real_data_dir_for_guard", "real_data_dir"]

_WRITE_MODE_CHARS = "wax+"
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC


def real_data_dir() -> Path:
    """The live bot's data folder, from the password database and not from HOME: ``<home of the user>/.trading-bot``."""
    import pwd

    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".trading-bot"


def _extra_protected_dirs() -> tuple[str, ...]:
    """More folders the guard protects, from ``TBOT_GUARD_EXTRA_PROTECTED_DIRS`` (``os.pathsep`` separated). It only ADDS to
    the real folder, never replaces it. It exists for an audit run with a temporary ``HOME``: the default ``data_dir`` is then
    ``$HOME/.trading-bot``, and naming that folder here makes every test that writes to the DEFAULT data folder fail by name,
    without the run ever touching the live ``~/.trading-bot``."""
    raw = os.environ.get("TBOT_GUARD_EXTRA_PROTECTED_DIRS", "")
    return tuple(os.path.realpath(each) for each in raw.split(os.pathsep) if each)


@pytest.fixture()
def _real_data_dir_for_guard() -> Path:
    """The folder the guard calls the real one. A fixture so the guard's own test can point it at a pretend folder."""
    return real_data_dir()


def _resolve(path: object) -> str | None:
    """``path`` as a real, absolute string, or ``None`` when it is not a path (a file descriptor, ``:memory:``)."""
    if isinstance(path, int) or path is None:
        return None
    try:
        text = os.fsdecode(os.fspath(path))
        if not text or text == ":memory:":
            return None
        return os.path.realpath(text)
    except (TypeError, ValueError, OSError):
        return None


def _sqlite_target(database: object, uri: bool) -> tuple[str | None, bool]:
    """``(path, read_only)`` of a ``sqlite3.connect`` argument."""
    if uri and isinstance(database, str) and database.startswith("file:"):
        rest = database[len("file:"):]
        path, _, query = rest.partition("?")
        read_only = "ro" in urllib.parse.parse_qs(query).get("mode", [])
        return _resolve(urllib.parse.unquote(path)), read_only
    return _resolve(database), False


@pytest.fixture(autouse=True)
def _no_test_writes_under_the_real_data_dir(monkeypatch, _real_data_dir_for_guard):
    """Refuse and record every write call whose target is under the real data folder; fail the test at teardown.

    Yields the list of refusals so the guard can be tested (``tests/test_the_suite_never_writes_under_the_real_data_dir.py``)."""
    root = os.path.realpath(os.fspath(_real_data_dir_for_guard))
    extra = _extra_protected_dirs()
    roots = (root, *extra)
    refused: list[str] = []

    def under(path: object) -> bool:
        resolved = _resolve(path)
        return resolved is not None and any(
            resolved == each or resolved.startswith(each + os.sep) for each in roots)

    def refuse(call: str, path: object, error=PermissionError):
        refused.append(f"{call}: {os.fspath(path) if isinstance(path, (str, bytes, os.PathLike)) else path!r}")
        return error(errno.EACCES, f"refused by the test guard: {call} under the real data folder", str(path))

    real_open = builtins.open
    real_os_open = os.open
    real_replace = os.replace
    real_rename = os.rename
    real_mkdir = os.mkdir
    real_connect = sqlite3.connect

    def guarded_open(file, mode="r", *args, **kwargs):
        if isinstance(mode, str) and any(c in mode for c in _WRITE_MODE_CHARS) and under(file):
            raise refuse(f"open(mode={mode!r})", file)
        return real_open(file, mode, *args, **kwargs)

    def guarded_os_open(path, flags, *args, **kwargs):
        if flags & _WRITE_FLAGS and under(path):
            raise refuse("os.open(write)", path)
        return real_os_open(path, flags, *args, **kwargs)

    def guarded_replace(src, dst, *args, **kwargs):
        for end in (src, dst):
            if under(end):
                raise refuse("os.replace", end)
        return real_replace(src, dst, *args, **kwargs)

    def guarded_rename(src, dst, *args, **kwargs):
        for end in (src, dst):
            if under(end):
                raise refuse("os.rename", end)
        return real_rename(src, dst, *args, **kwargs)

    def guarded_mkdir(path, *args, **kwargs):
        if under(path):
            raise refuse("os.mkdir", path)
        return real_mkdir(path, *args, **kwargs)

    def guarded_connect(database, *args, **kwargs):
        target, read_only = _sqlite_target(database, bool(kwargs.get("uri")) or (len(args) >= 7 and bool(args[6])))
        if target is not None and not read_only and under(target):
            raise refuse("sqlite3.connect", database, sqlite3.OperationalError)
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(io, "open", guarded_open)
    monkeypatch.setattr(os, "open", guarded_os_open)
    monkeypatch.setattr(os, "replace", guarded_replace)
    monkeypatch.setattr(os, "rename", guarded_rename)
    monkeypatch.setattr(os, "mkdir", guarded_mkdir)
    monkeypatch.setattr(sqlite3, "connect", guarded_connect)
    yield refused
    assert not refused, f"a test wrote under the real data folder ({root}): {refused}"
