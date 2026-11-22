"""Row 19's three text hunks for files this branch does not own (``hunks/``, for the integrator).

``src/tbot/app.py`` and ``src/tbot/web/static/index.html`` are edited by other wave-3 branches, and
``src/tbot/data/webull_held_read.py`` belongs to the money group; this branch ships each change as a
patch with its test. Each test applies the patch to a copy of the file in a temporary folder (or
reads the file itself once the integrator has applied the hunk) and checks the words.

The mistake they keep out: the held-read boot line and the page's DEAD FEED text said a held read is
"skipped when ... a breaker is open", which stopped being true for a pause that timeouts alone opened
(row 19, 21 Nov 2026), and the docstrings of the reader said the same.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HUNKS = ROOT / "hunks"

BOOT_OLD = "when the window has no room or a breaker is open"
BOOT_MARK = "timeouts alone does not stop it);"
BOOT_FRAGMENTS = ("when the window has no room, or when a pause is open that began with a rate",
                  "limit (HTTP 429), a server error or a connection error; a pause that began with",
                  BOOT_MARK)
PAGE_NEW = ("A pause that began with timeouts alone does not stop that request. A pause that began "
            "with a rate limit (HTTP 429), a server error or a connection error still does. ")


def _patched(rel: str, patch: str, marker: str) -> str:
    """The text of ``rel`` with the hunk applied: the file itself when the integrator already
    applied it (``marker`` is in it), else a copy in a temporary folder with ``git apply``."""
    text = (ROOT / rel).read_text()
    if marker in text:
        return text
    if shutil.which("git") is None:
        pytest.skip("git is not available")
    return _apply(rel, patch)


def _apply(rel: str, patch: str) -> str:
    import tempfile

    patch_file = HUNKS / patch
    assert patch_file.is_file(), f"{patch} is missing from hunks/"
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / rel
        target.parent.mkdir(parents=True)
        shutil.copy(ROOT / rel, target)
        for args in (["--check"], []):
            done = subprocess.run(["git", "apply", *args, str(patch_file)], cwd=tmp,
                                  capture_output=True, text=True)
            assert done.returncode == 0, f"{patch} does not apply: {done.stderr}"
        return target.read_text()


def test_the_held_read_boot_sentence_said_a_breaker_stops_it():
    text = _patched("src/tbot/app.py", "H-heldread-boot-sentence.patch", BOOT_MARK)
    assert BOOT_OLD not in text, "the boot line still says any breaker stops the read"
    for fragment in BOOT_FRAGMENTS:
        assert fragment in text, fragment
    # the prefix the board matches is unchanged, and so is the rest of the line
    assert 'f"held read: ON, {mode}. When a held long_term lot has no chain quote fresher "' in text
    assert "ONE batched read of its contract is sent just before the " in text


def test_the_dead_feed_text_said_a_pause_stops_the_held_read():
    text = _patched("src/tbot/web/static/index.html", "H-heldread-deadfeed-clause.patch",
                    PAGE_NEW[:40])
    start = text.index("const deadFeedStops=")
    block = text[start:text.index(";", text.index("See \\\"A HELD LOT CANNOT BE SOLD NOW", start))]
    assert PAGE_NEW in block
    # the pins of tests/test_p21_fix_round.py stay true
    assert "one request for all held lots that need a quote" in block
    assert "only while held_read_mode is act" in block
    assert "one contract at a time" not in block


def test_the_reader_docstring_said_any_open_breaker_holds_the_read():
    text = _patched("src/tbot/data/webull_held_read.py", "H-heldread-webull-held-read-docstring.patch",
                    "a pause that timeouts alone opened")
    assert "the shared breaker or the watch breaker open" not in text
    assert "a pause that timeouts alone opened" in text


def test_a_hunk_edited_a_file_this_branch_owns():
    """Each patch touches one file this branch does not own, and nothing it does."""
    owned = {"src/tbot/data/webull_quotes.py", "src/tbot/data/webull_chain.py"}
    for patch in HUNKS.glob("H-heldread-*.patch"):
        files = set(re.findall(r"^diff --git a/(\S+) b/", patch.read_text(), re.M))
        assert files and not files & owned, (patch.name, files)
        assert len(files) == 1, (patch.name, files)
