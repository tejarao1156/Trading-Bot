"""Which code this process loaded: a commit and a fingerprint of the files, in the boot log and on the first ladder row (E2, W3, 27 Nov 2026).

THE MISTAKE. A commit ref is not the code a process runs. A forced worktree can move a branch while the main checkout keeps older files, and an
uncommitted edit changes the files with no new commit. The boot lines of 27 Nov 2026 name no commit, so a daily comparison of "what changed, and how
did it respond" could date a change only from a person's memory and from go-live prose. Only the process, at its boot, can say which files it had.

WHAT IT SAYS. ``build: commit 9911e0e6 on base_tsla, code 57811dff10b0 (<n> files)``. The commit is read from ``.git`` (HEAD, the loose ref, the
packed refs, a worktree's gitdir and commondir); the CODE FINGERPRINT is the first 12 hex of the SHA-256 of the sorted lines ``path NUL blob-sha`` of
every file under ``src/tbot``, where the blob SHA-1 is git's own (``blob <size> NUL <bytes>``). Built the same way from ``git ls-tree -r <commit>`` it is
equal, so an offline script can tell whether the files of a start equal a commit (``fingerprint_of_blobs``). A file that is not tracked, or one that was
edited, moves the fingerprint and leaves the commit as it is: that is the point.

THE TOKEN. ``build_token`` is appended to the FIRST ``process start`` row of the ladder (``Application._record_capability``): ``; build 9911e0e6
code 57811dff10b0``, and ``; dry_run`` for a candidate, a ``--dry-run`` or a ``--once`` start, which is not a restart that loaded a change (the readers of the start rows
that decide from them, ``paper_changes.derive_live_from`` and ``eod_review.load_process_starts``, skip it). ``main`` forces a dry run AFTER ``build`` has reported the build, so the first ladder row marks it from the configuration as it stands when the row
is written (``mark_dry_run``). The prefix ``process start; `` is unchanged: every reader of the start rows reads that prefix.

Standard library only. Reads files; writes nothing, starts no process, imports no network library and nothing of ``tbot``: this module is read by
the bot at its boot and must never be able to stop it (every read is guarded and a fault is a stated reason and an empty token). Not locked to paper in
code: it is a record, on every profile. ``BUILD_LINE_ENABLED`` False is the way back: no line, no token.
"""
from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "BUILD_LINE_ENABLED",
    "Build",
    "StartBuild",
    "build_line",
    "build_token",
    "fingerprint_of_blobs",
    "parse_start_reason",
    "read_build",
    "report_build",
]

BUILD_LINE_ENABLED = True
"""The one switch (a module constant: no settings row, no ``TBOT_*`` name). False: no log line and no token."""
FINGERPRINT_HEX = 12
COMMIT_HEX = 8
_SHA = re.compile(r"^[0-9a-f]{40}$")
_TOKEN = re.compile(r"; build (?P<commit>[0-9a-f]{8}|unknown) code (?P<code>[0-9a-f]{12}|unknown)(?P<dry>; dry_run)?")
_DRY_ONLY = re.compile(r"; dry_run\s*$")
_SOURCE_DIR = ("src", "tbot")
_SKIP_DIRS = frozenset({"__pycache__"})


@dataclass(frozen=True, slots=True)
class Build:
    """What a checkout holds: the commit (``None`` with ``commit_why``), the branch (``None`` when detached), the code fingerprint and its file count."""

    commit: str | None
    branch: str | None
    commit_why: str | None
    fingerprint: str | None
    files: int


@dataclass(frozen=True, slots=True)
class StartBuild:
    """The build named on a ``process start`` row: the 8-hex commit (``None``: none named), the 12-hex fingerprint, and whether it was a dry run."""

    commit: str | None
    code: str | None
    dry_run: bool


# ------------------------------------------------------------------------------------------------------ the fingerprint
def _blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def fingerprint_of_blobs(blobs: dict[str, str]) -> str:
    """``{repo-relative path: git blob sha}`` -> the 12-hex code fingerprint. Equal for ``git ls-tree -r`` of a commit and for a walk of the files."""
    digest = hashlib.sha256()
    for path in sorted(blobs):
        digest.update(path.encode("utf-8", "surrogateescape") + b"\0" + blobs[path].encode("ascii") + b"\n")
    return digest.hexdigest()[:FINGERPRINT_HEX]


def _walk_blobs(root: Path) -> dict[str, str]:
    """The blob SHA of every file under ``<root>/src/tbot``, keyed by its repo-relative path with forward slashes. Compiled files, caches and dot
    files are not code and are left out."""
    base = root.joinpath(*_SOURCE_DIR)
    out: dict[str, str] = {}
    for folder, dirs, names in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and not d.startswith("."))
        for name in sorted(names):
            if name.startswith(".") or name.endswith((".pyc", ".pyo")):
                continue
            path = Path(folder) / name
            try:
                with open(path, "rb") as handle:
                    data = handle.read()
            except OSError:
                continue
            out[path.relative_to(root).as_posix()] = _blob_sha(data)
    return out


# ------------------------------------------------------------------------------------------------------ the commit
def _read_text(path: Path) -> str | None:
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8", "replace").strip()
    except OSError:
        return None


def _git_dirs(root: Path) -> tuple[Path | None, Path | None, str | None]:
    """``(gitdir, commondir, why)``: the folder that holds HEAD and the folder that holds the refs (the same for a plain checkout)."""
    dot = root / ".git"
    if dot.is_dir():
        gitdir = dot
    elif dot.is_file():
        text = _read_text(dot) or ""
        if not text.startswith("gitdir:"):
            return None, None, "the .git file names no gitdir"
        target = Path(text.split(":", 1)[1].strip())
        gitdir = target if target.is_absolute() else (root / target)
    else:
        return None, None, "no .git folder"
    common = gitdir
    pointer = _read_text(gitdir / "commondir")
    if pointer:
        common = Path(pointer) if Path(pointer).is_absolute() else (gitdir / pointer)
    return gitdir, common, None


def _packed_ref(common: Path, ref: str) -> str | None:
    text = _read_text(common / "packed-refs")
    if not text:
        return None
    for line in text.splitlines():
        if line.startswith(("#", "^")):
            continue
        sha, _, name = line.partition(" ")
        if name.strip() == ref and _SHA.match(sha):
            return sha
    return None


def _read_commit(root: Path) -> tuple[str | None, str | None, str | None]:
    """``(commit, branch, why)``. Never raises."""
    try:
        gitdir, common, why = _git_dirs(root)
        if gitdir is None or common is None:
            return None, None, why
        head = _read_text(gitdir / "HEAD")
        if not head:
            return None, None, "HEAD cannot be read"
        if _SHA.match(head):
            return head, None, None
        if not head.startswith("ref:"):
            return None, None, "HEAD is neither a ref nor a commit"
        ref = head.split(":", 1)[1].strip()
        branch = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref
        for folder in (gitdir, common):
            value = _read_text(folder / ref)
            if value and _SHA.match(value):
                return value, branch, None
        packed = _packed_ref(common, ref) or _packed_ref(gitdir, ref)
        if packed:
            return packed, branch, None
        return None, branch, f"the ref {ref} names no commit (no loose ref, no packed ref)"
    except Exception as exc:            # a read of a git folder must never stop a boot
        return None, None, f"the git folder could not be read ({type(exc).__name__})"


def read_build(root: Path | str) -> Build:
    """The commit and the code fingerprint of the checkout at ``root``. Never raises: a fault is a stated reason."""
    try:
        base = Path(root)
        commit, branch, why = _read_commit(base)
        blobs = _walk_blobs(base)
        fingerprint = fingerprint_of_blobs(blobs) if blobs else None
        return Build(commit, branch, why, fingerprint, len(blobs))
    except Exception as exc:
        return Build(None, None, f"the checkout could not be read ({type(exc).__name__})", None, 0)


# ------------------------------------------------------------------------------------------------------ text
def build_line(build: Build) -> str:
    """The one INFO line of the boot (empty when the line is switched off)."""
    if not BUILD_LINE_ENABLED:
        return ""
    where = f" on {build.branch}" if build.branch else ""
    code = build.fingerprint or "unknown"
    files = f" ({build.files} files)" if build.fingerprint else ""
    if build.commit:
        return f"build: commit {build.commit[:COMMIT_HEX]}{where}, code {code}{files}"
    return f"build: commit unknown ({build.commit_why or 'not read'}){where}, code {code}{files}"


def build_token(build: Build, *, dry_run: bool = False) -> str:
    """The text appended to the first ``process start`` row (empty when the line is switched off)."""
    if not BUILD_LINE_ENABLED:
        return ""
    commit = build.commit[:COMMIT_HEX] if build.commit else "unknown"
    token = f"; build {commit} code {build.fingerprint or 'unknown'}"
    return mark_dry_run(token, dry_run)


def mark_dry_run(token: str, dry_run: bool) -> str:
    """``token`` with ``; dry_run`` at its end when the process is a dry run NOW. ``build`` reports the build before ``main`` forces a dry run for ``--once`` and
    ``--dry-run``, so the first ladder row marks it from the configuration as it stands when the row is written. An empty token (the build line is off) stays
    empty, and a token that is already marked is not marked twice."""
    if not token or not dry_run or token.rstrip().endswith("; dry_run"):
        return token
    return token + "; dry_run"


def parse_start_reason(reason: str | None) -> StartBuild:
    """The build named on a ``process start`` reason. A row with no token (every start before this build) names none."""
    text = reason or ""
    found = _TOKEN.search(text)
    if found is None:
        return StartBuild(None, None, bool(_DRY_ONLY.search(text)))
    commit, code = found.group("commit"), found.group("code")
    return StartBuild(None if commit == "unknown" else commit, None if code == "unknown" else code, bool(found.group("dry")))


def default_root() -> Path:
    """The repository root of the code that is running: ``src/tbot/ops/build_id.py`` is three folders under it."""
    return Path(__file__).resolve().parents[3]


def report_build(config: object, *, log: logging.Logger, repo_root: object = None) -> str:
    """Log the build line once and return the token for the first ladder row. A fault is one WARNING and an empty token: a boot never stops for
    a line about itself."""
    try:
        if not BUILD_LINE_ENABLED:
            return ""
        root = default_root() if repo_root is None else repo_root
        if not isinstance(root, str | os.PathLike):
            raise TypeError(f"the checkout root is a {type(root).__name__}")
        build = read_build(root)
        dry = bool(config.get("dry_run") is True) if hasattr(config, "get") else False
        line = build_line(build)
        if line:
            log.info("%s", line)
        return build_token(build, dry_run=dry)
    except Exception as exc:
        with contextlib.suppress(Exception):
            log.warning("the build could not be reported (%s: %s); the start row carries no build token", type(exc).__name__, exc)
        return ""
