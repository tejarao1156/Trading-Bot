"""Row 19's three text hunks for files this branch does not own (``hunks/``, for the integrator).

``src/tbot/app.py`` and ``src/tbot/web/static/index.html`` are edited by other wave-3 branches, and
``src/tbot/data/webull_held_read.py`` belongs to the money group; this branch ships each change as a
patch with its test. Each test applies the patch to a copy of the file in a temporary folder (or
reads the file itself once the integrator has applied the hunk) and checks the words.

The mistakes they keep out: the held-read boot line and the page's DEAD FEED text said a held read is
"skipped when ... a breaker is open", which stopped being true for a pause that timeouts alone opened
(row 19, 21 Nov 2026); the first replacement was STATIC, so it was false after the stated rollback
(``HELD_READ_THROUGH_TIMEOUT_PAUSE`` False) and it dropped the held read's own pause and a 401 as
reasons the read stays shut (S3 of the review of 22 Nov 2026). The boot clause now comes from
``held_read_pause_words()``, which reads the constant.

The patches are applied with ``patch -p1``, never ``git apply``: the home folder is itself a git
repository, and ``git apply`` run inside a folder under it applies nothing and prints nothing.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

import tbot.data.webull_quotes as wq

ROOT = Path(__file__).resolve().parents[1]
HUNKS = ROOT / "hunks"

BOOT_OLD = "when the window has no room or a breaker is open"
BOOT_MARK = "{held_read_pause_words()}"
# HELD-READ-EVERY-5S, fix round 1 (S1): hunks/app-py-2.patch makes the boot line read the rule in force, so once it is applied
# the line holds this form instead. Both forms say the reader's rule; the real-line check below accepts either.
BOOT_MARK_2 = "{held_read_pause_words(keep)}"
BOOT_NEW = 'f"when the window has no room, or when {held_read_pause_words()}); {what}, off the printed bid "'
BOOT_IMPORT = "    WebullQuotes,\n    held_read_pause_words,\n    open_basis_from_reader,\n"
PAGE_MARK = "is said in the \\\"held read:\\\" line of the boot log. "
DOC_MARK = "``HELD_READ_THROUGH_TIMEOUT_PAUSE`` is True and timeouts alone opened it"


def _patched(rel: str, patch: str, marker: str) -> str:
    """The text of ``rel`` with the hunk applied: the file itself when the integrator already
    applied it (``marker`` is in it), else a copy in a temporary folder patched with ``patch -p1``."""
    text = (ROOT / rel).read_text()
    if marker in text:
        return text
    if shutil.which("patch") is None:
        pytest.skip("patch is not available")
    return _apply(rel, patch)


def _apply(rel: str, patch: str) -> str:
    patch_file = HUNKS / patch
    assert patch_file.is_file(), f"{patch} is missing from hunks/"
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / rel
        target.parent.mkdir(parents=True)
        shutil.copy(ROOT / rel, target)
        for args in (["--dry-run"], []):
            done = subprocess.run(["patch", "-p1", "-s", *args, "-i", str(patch_file)], cwd=tmp,
                                  capture_output=True, text=True)
            assert done.returncode == 0, f"{patch} does not apply: {done.stdout} {done.stderr}"
        return target.read_text()


def test_the_held_read_boot_sentence_said_a_breaker_stops_it():
    on_disk = (ROOT / "src/tbot/app.py").read_text()
    text = on_disk if BOOT_MARK_2 in on_disk else _patched("src/tbot/app.py", "H-heldread-boot-sentence.patch", BOOT_MARK)
    assert BOOT_OLD not in text, "the boot line still says any breaker stops the read"
    assert BOOT_NEW in text or BOOT_NEW.replace("held_read_pause_words()", "held_read_pause_words(keep)") in text, \
        "the boot line does not read the rule from the reader"
    assert BOOT_IMPORT in text, "app.py does not import held_read_pause_words"
    # the prefix the board matches is unchanged, and so is the rest of the line
    assert 'f"held read: ON, {mode}. When a held long_term lot has no chain quote fresher "' in text
    assert "ONE batched read of its contract is sent just before the " in text


def test_the_boot_sentence_was_static_and_false_after_the_rollback():
    """The sentence is built from ``held_read_pause_words()``, which reads the constant: it names the
    held read's own pause and every kind of failure that keeps the shared pause shut, and after the
    rollback (the constant False) it says any shared pause holds the read. When ``app.py`` already
    holds the hunk, the real boot line is checked; else the hunk text and the function are."""
    text = (ROOT / "src/tbot/app.py").read_text()
    if BOOT_MARK in text or BOOT_MARK_2 in text:
        from types import SimpleNamespace

        from tbot.app import _report_held_read
        from tbot.config import load_config

        config = dict(load_config({}))
        old = wq.HELD_READ_THROUGH_TIMEOUT_PAUSE
        try:
            for through in (True, False):
                wq.HELD_READ_THROUGH_TIMEOUT_PAUSE = through
                line = _report_held_read(config, config, {}, {}, SimpleNamespace(),
                                         builder_present=True, read_only=False)
                assert wq.held_read_pause_words() in line
                assert ("timeouts alone did not open it" in line) is through
                assert ("whatever opened it" in line) is (not through)
        finally:
            wq.HELD_READ_THROUGH_TIMEOUT_PAUSE = old
    else:
        patched = _patched("src/tbot/app.py", "H-heldread-boot-sentence.patch", BOOT_MARK)
        assert BOOT_NEW in patched
    for through in (True, False):
        old = wq.HELD_READ_THROUGH_TIMEOUT_PAUSE
        try:
            wq.HELD_READ_THROUGH_TIMEOUT_PAUSE = through
            words = wq.held_read_pause_words()
        finally:
            wq.HELD_READ_THROUGH_TIMEOUT_PAUSE = old
        assert "the held read's own pause is open" in words
        assert ("401" in words) is through


def test_the_dead_feed_text_said_a_pause_stops_the_held_read():
    text = _patched("src/tbot/web/static/index.html", "H-heldread-deadfeed-clause.patch", PAGE_MARK)
    start = text.index("const deadFeedStops=")
    block = text[start:text.index(";", text.index("See \\\"A HELD LOT CANNOT BE SOLD NOW", start))]
    # neutral: true whatever the constant says, and it names the reasons that still stop the read
    assert PAGE_MARK in block
    for must in ("its own pause is open", "rate limit (HTTP 429)", "a server error", "a 401",
                 "an unclassified error", "a connection error",
                 "Whether a pause that timeouts alone opened also stops it"):
        assert must in block, must
    assert "does not stop that request" not in block, "the page text is static and false after a rollback"
    # the pins of tests/test_p21_fix_round.py stay true
    assert "one request for all held lots that need a quote" in block
    assert "only while held_read_mode is act" in block
    assert "one contract at a time" not in block


def test_the_reader_docstring_said_any_open_breaker_holds_the_read():
    text = _patched("src/tbot/data/webull_held_read.py", "H-heldread-webull-held-read-docstring.patch",
                    DOC_MARK)
    assert "the shared breaker or the watch breaker open" not in text
    assert DOC_MARK in text
    flat = " ".join(text.split())          # the docstring wraps its lines
    assert "a rate limit, a server error, a 401, a connection error" in flat


def test_a_hunk_edited_a_file_this_branch_owns():
    """Each patch touches one file this branch does not own, and nothing it does."""
    owned = {"src/tbot/data/webull_quotes.py", "src/tbot/data/webull_chain.py"}
    for patch in HUNKS.glob("H-heldread-*.patch"):
        files = set(re.findall(r"^diff --git a/(\S+) b/", patch.read_text(), re.M))
        assert files and not files & owned, (patch.name, files)
        assert len(files) == 1, (patch.name, files)


def test_the_hunks_were_applied_with_git_apply_inside_a_repository():
    """``git apply`` run inside a folder under a git repository (the home folder is one) applies
    nothing and prints nothing. The helper above uses ``patch -p1``; this keeps it so."""
    source = Path(__file__).read_text()
    assert '["patch", "-p1"' in source
    assert not re.search(r'\["git", "apply"', source.split("def test_the_hunks_were_applied")[0])
