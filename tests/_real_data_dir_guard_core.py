"""The interposers of the real-data-folder guard, with no dependency on pytest (DATA-DIR, 21 Nov 2026; fix round 22 Nov).

`tests/_real_data_dir_guard.py` wraps :func:`install` in a fixture. A child Python process that a test starts loads this
file by path through `tests/_guard_child/sitecustomize.py` and calls :func:`install_in_child`, so it must import nothing
from pytest or from the repository: the standard library only. Read the docstring of `tests/_real_data_dir_guard.py` for
the contract (what is refused, what cannot be seen).
"""
from __future__ import annotations

import builtins
import errno
import io
import os
import shutil
import sqlite3
import sqlite3.dbapi2
import sys
import urllib.parse

WRITE_MODE_CHARS = "wax+"
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

#: What :func:`install` patches, by ``<module>.<name>``. The docstring of the guard names every one, and a test fails the
#: build if this list and the patches or the docstring drift apart.
GUARDED_CALLS = (
    "builtins.open", "io.open", "io.FileIO", "os.open", "os.replace", "os.rename", "os.mkdir",
    "os.unlink", "os.remove", "os.rmdir", "os.truncate", "os.symlink", "os.link",
    "shutil.rmtree", "sqlite3.connect", "sqlite3.dbapi2.connect", "_sqlite3.connect",
)

_UNPLACED = object()
"""A path that cannot be placed (a descriptor whose own path is unknown). Where it matters it is refused."""


def _fd_path(fd: int) -> str | None:
    """The path of the folder that descriptor ``fd`` names, or ``None`` when the platform will not say."""
    try:
        import fcntl

        get_path = getattr(fcntl, "F_GETPATH", None)
        if get_path is not None:                                  # macOS
            raw = fcntl.fcntl(fd, get_path, b"\0" * 1024)
            return os.fsdecode(raw.split(b"\0", 1)[0]) or None
    except Exception:
        pass
    for candidate in (f"/proc/self/fd/{fd}", f"/dev/fd/{fd}"):    # Linux
        try:
            return os.readlink(candidate)
        except OSError:
            continue
    return None


def resolve(path: object, dir_fd: int | None = None) -> object:
    """``path`` as a real, absolute string; ``None`` when it is not a path (a file descriptor, ``:memory:``); the
    ``_UNPLACED`` marker when it is relative to a folder descriptor that cannot be placed."""
    if isinstance(path, int) or path is None:
        return None
    try:
        text = os.fsdecode(os.fspath(path))
        if not text or text == ":memory:":
            return None
        if dir_fd is not None and not os.path.isabs(text):
            base = _fd_path(dir_fd)
            if base is None:
                return _UNPLACED
            text = os.path.join(base, text)
        return os.path.realpath(text)
    except (TypeError, ValueError, OSError):
        return None


def sqlite_target(database: object, uri: bool) -> tuple[object, bool]:
    """``(path, read_only)`` of a ``sqlite3.connect`` argument."""
    if uri and isinstance(database, str) and database.startswith("file:"):
        rest = database[len("file:"):]
        path, _, query = rest.partition("?")
        read_only = "ro" in urllib.parse.parse_qs(query).get("mode", [])
        return resolve(urllib.parse.unquote(path)), read_only
    return resolve(database), False


class Patcher:
    """The two methods of pytest's ``monkeypatch`` that :func:`install` uses, for a process that has no pytest."""

    def __init__(self) -> None:
        self._undo: list[tuple[object, str, object]] = []

    def setattr(self, target: object, name: str, value: object) -> None:
        self._undo.append((target, name, getattr(target, name)))
        setattr(target, name, value)

    def undo(self) -> None:
        for target, name, old in reversed(self._undo):
            setattr(target, name, old)
        self._undo.clear()


def install(roots: tuple[str, ...], refused: list[str], patcher, *, child_log: str | None = None) -> None:
    """Interpose on every guarded call. A call whose target is under one of ``roots`` is not made: it is recorded in
    ``refused`` (and appended to ``child_log`` when given) and raises ``PermissionError`` (``sqlite3.OperationalError``
    for a database). ``patcher`` has ``setattr(target, name, value)``."""
    real_open = builtins.open
    real_os_open = os.open
    real_replace = os.replace
    real_rename = os.rename
    real_mkdir = os.mkdir
    real_unlink = os.unlink
    real_remove = os.remove
    real_rmdir = os.rmdir
    real_truncate = os.truncate
    real_symlink = os.symlink
    real_link = os.link
    real_rmtree = shutil.rmtree
    real_connect = sqlite3.connect
    # A second install (a child pytest that also starts with the guard from `sitecustomize`, or a fixture driven by hand on top
    # of the autouse one) stacks on the first: its class derives from the first guard's class, and its metaclass from the
    # first's metaclass. Two metaclasses that are not related raise "metaclass conflict", and every test of the child errored
    # at setup (found by the child-process audit). `real_fileio` stays the REAL class, for `isinstance`.
    previous_fileio = io.FileIO
    real_fileio = getattr(previous_fileio, "_tbot_guard_real", previous_fileio)
    log_open = builtins.open                      # the real one, for the child's log

    def under(path: object, dir_fd: int | None = None) -> bool:
        resolved = resolve(path, dir_fd)
        if resolved is _UNPLACED:
            return True                           # a descriptor that cannot be placed: refused, never guessed
        return isinstance(resolved, str) and any(
            resolved == each or resolved.startswith(each + os.sep) for each in roots)

    def refuse(call: str, path: object, error=PermissionError):
        shown = os.fspath(path) if isinstance(path, (str, bytes, os.PathLike)) else repr(path)
        line = f"{call}: {shown}"
        if child_log is not None:
            line = f"child process (pid {os.getpid()}) {line}"
            try:
                with log_open(child_log, "a") as handle:
                    handle.write(line + "\n")
            except Exception:
                pass
        refused.append(line)
        return error(errno.EACCES, f"refused by the test guard: {call} under the real data folder", str(shown))

    def guarded_open(file, mode="r", *args, **kwargs):
        if isinstance(mode, str) and any(c in mode for c in WRITE_MODE_CHARS) and under(file):
            raise refuse(f"open(mode={mode!r})", file)
        return real_open(file, mode, *args, **kwargs)

    def guarded_os_open(path, flags, *args, **kwargs):
        if flags & WRITE_FLAGS and under(path, kwargs.get("dir_fd")):
            raise refuse("os.open(write)", path)
        return real_os_open(path, flags, *args, **kwargs)

    def guarded_replace(src, dst, *args, **kwargs):
        for end, fd in ((src, kwargs.get("src_dir_fd")), (dst, kwargs.get("dst_dir_fd"))):
            if under(end, fd):
                raise refuse("os.replace", end)
        return real_replace(src, dst, *args, **kwargs)

    def guarded_rename(src, dst, *args, **kwargs):
        for end, fd in ((src, kwargs.get("src_dir_fd")), (dst, kwargs.get("dst_dir_fd"))):
            if under(end, fd):
                raise refuse("os.rename", end)
        return real_rename(src, dst, *args, **kwargs)

    def guarded_mkdir(path, *args, **kwargs):
        if under(path, kwargs.get("dir_fd")):
            raise refuse("os.mkdir", path)
        return real_mkdir(path, *args, **kwargs)

    def guarded_unlink(path, *args, **kwargs):
        if under(path, kwargs.get("dir_fd")):
            raise refuse("os.unlink", path)
        return real_unlink(path, *args, **kwargs)

    def guarded_remove(path, *args, **kwargs):
        if under(path, kwargs.get("dir_fd")):
            raise refuse("os.remove", path)
        return real_remove(path, *args, **kwargs)

    def guarded_rmdir(path, *args, **kwargs):
        if under(path, kwargs.get("dir_fd")):
            raise refuse("os.rmdir", path)
        return real_rmdir(path, *args, **kwargs)

    def guarded_truncate(path, *args, **kwargs):
        if under(path):
            raise refuse("os.truncate", path)
        return real_truncate(path, *args, **kwargs)

    def guarded_symlink(src, dst, *args, **kwargs):
        if under(dst, kwargs.get("dir_fd")):
            raise refuse("os.symlink", dst)
        return real_symlink(src, dst, *args, **kwargs)

    def guarded_link(src, dst, *args, **kwargs):
        for end, fd in ((src, kwargs.get("src_dir_fd")), (dst, kwargs.get("dst_dir_fd"))):
            if under(end, fd):
                raise refuse("os.link", end)
        return real_link(src, dst, *args, **kwargs)

    def guarded_rmtree(path, *args, **kwargs):
        if under(path, kwargs.get("dir_fd")):
            raise refuse("shutil.rmtree", path)
        return real_rmtree(path, *args, **kwargs)

    guarded_rmtree.avoids_symlink_attacks = getattr(real_rmtree, "avoids_symlink_attacks", False)  # type: ignore[attr-defined]

    def guarded_connect(database, *args, **kwargs):
        target, read_only = sqlite_target(database, bool(kwargs.get("uri")) or (len(args) >= 7 and bool(args[6])))
        if isinstance(target, str) and not read_only and under(target):
            raise refuse("sqlite3.connect", database, sqlite3.OperationalError)
        return real_connect(database, *args, **kwargs)

    class _FileIOMeta(type(previous_fileio)):                         # type: ignore[misc]
        """`isinstance(x, io.FileIO)` stays true for the real files that `open` makes, and a subclass keeps working."""

        def __instancecheck__(cls, obj):
            return isinstance(obj, real_fileio)

        def __subclasscheck__(cls, sub):
            return issubclass(sub, real_fileio)

    class GuardedFileIO(previous_fileio, metaclass=_FileIOMeta):      # type: ignore[misc, valid-type]
        def __init__(self, file, mode="r", *args, **kwargs):
            if isinstance(mode, str) and any(c in mode for c in WRITE_MODE_CHARS) and under(file):
                raise refuse(f"io.FileIO(mode={mode!r})", file)
            super().__init__(file, mode, *args, **kwargs)

    GuardedFileIO._tbot_guard_real = real_fileio                       # type: ignore[attr-defined]
    patcher.setattr(builtins, "open", guarded_open)
    patcher.setattr(io, "open", guarded_open)
    patcher.setattr(io, "FileIO", GuardedFileIO)
    patcher.setattr(os, "open", guarded_os_open)
    patcher.setattr(os, "replace", guarded_replace)
    patcher.setattr(os, "rename", guarded_rename)
    patcher.setattr(os, "mkdir", guarded_mkdir)
    patcher.setattr(os, "unlink", guarded_unlink)
    patcher.setattr(os, "remove", guarded_remove)
    patcher.setattr(os, "rmdir", guarded_rmdir)
    patcher.setattr(os, "truncate", guarded_truncate)
    patcher.setattr(os, "symlink", guarded_symlink)
    patcher.setattr(os, "link", guarded_link)
    patcher.setattr(shutil, "rmtree", guarded_rmtree)
    patcher.setattr(sqlite3, "connect", guarded_connect)
    patcher.setattr(sqlite3.dbapi2, "connect", guarded_connect)
    try:
        import _sqlite3
    except ImportError:                                                # pragma: no cover
        return
    patcher.setattr(_sqlite3, "connect", guarded_connect)


def install_in_child() -> None:
    """Called by `tests/_guard_child/sitecustomize.py` in a child Python process: protect the folders the parent named in
    ``TBOT_GUARD_CHILD_ROOTS`` and log each refusal to ``TBOT_GUARD_CHILD_LOG``. Never raises (a broken guard must not
    break the child)."""
    roots_text = os.environ.get("TBOT_GUARD_CHILD_ROOTS", "")
    log_path = os.environ.get("TBOT_GUARD_CHILD_LOG")
    roots = tuple(each for each in roots_text.split(os.pathsep) if each)
    if not roots or not log_path:
        return
    try:
        install(roots, [], Patcher(), child_log=log_path)
    except Exception as exc:                                           # pragma: no cover
        print(f"real-data-folder guard: not installed in this child ({exc!r})", file=sys.stderr)
