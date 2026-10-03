"""The environment a test's child interpreter needs to import the code under test.

The project venv is an editable install of the MAIN checkout, so a child
interpreter started with ``sys.executable`` from a git worktree imports main's
``tbot`` unless something puts the worktree's first. ``PYTHONPATH`` is the only
thing a child reads before the editable finder (entries on it precede
site-packages, where the ``.pth`` entry is appended), but it splits on a colon
and this repository's path, and every worktree beneath it, holds one
(``https:/github.com/...``).

So the entry is a *shim directory* whose path has no colon, holding one symlink
named ``tbot`` to the running checkout's ``src/tbot``. The editable install
provides nothing else: ``src`` holds the single package ``tbot``, the install
has no data files, and its only entry point (``tbot = tbot.app:main``) imports
``tbot``. ``scripts`` and ``research`` are found from a child's own working
directory or script directory, as before.

``install`` / ``uninstall`` are called by the session hooks in ``conftest.py``
and nowhere else; importing this module changes nothing. NEW tests that build
a child's environment themselves (``env=...``) use ``child_env``.
"""
import os
import shutil
import tempfile
from pathlib import Path

_CHECKOUT = Path(__file__).resolve().parents[1]
SRC_TBOT = _CHECKOUT / "src" / "tbot"

_shim: Path | None = None
_UNSET = object()
_previous = _UNSET


def build_shim(src_tbot: Path, parent: Path | None = None) -> Path:
    """Make a fresh colon-free directory holding ``tbot`` -> ``src_tbot``."""
    if parent is not None and ":" in str(parent):
        raise ValueError(f"shim parent {parent} holds a colon; PYTHONPATH would split it")
    for base in ([parent] if parent is not None else [tempfile.gettempdir(), "/tmp"]):
        if ":" in str(base):
            continue
        shim = Path(tempfile.mkdtemp(prefix="tbot-child-shim-", dir=str(base))).resolve()
        if ":" in str(shim):  # a resolved symlink can still introduce one
            shim.rmdir()
            continue
        (shim / "tbot").symlink_to(Path(src_tbot).resolve(), target_is_directory=True)
        return shim
    raise ValueError("no temporary directory without a colon in its path was available")


def shim_dir() -> Path:
    """The session's shim directory, built on first use for the running checkout."""
    global _shim
    if _shim is None or not _shim.is_dir():
        _shim = build_shim(SRC_TBOT)
    return _shim


def child_env(base: dict | None = None) -> dict:
    """``base`` (default: ``os.environ``) with the shim first on ``PYTHONPATH``."""
    env = dict(os.environ if base is None else base)
    shim = str(shim_dir())
    rest = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p and p != shim]
    env["PYTHONPATH"] = os.pathsep.join([shim, *rest])
    return env


def install() -> None:
    """Export the shim into ``os.environ`` so every child interpreter inherits it."""
    global _previous
    if _previous is _UNSET:
        _previous = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = child_env()["PYTHONPATH"]


def uninstall() -> None:
    """Undo ``install`` exactly and delete the shim directory."""
    global _shim, _previous
    if _previous is not _UNSET:
        if _previous is None:
            os.environ.pop("PYTHONPATH", None)
        else:
            os.environ["PYTHONPATH"] = _previous
        _previous = _UNSET
    if _shim is not None:
        # Remove the symlink itself, never what it points at.
        link = _shim / "tbot"
        if link.is_symlink():
            link.unlink()
        shutil.rmtree(_shim, ignore_errors=True)
        _shim = None
