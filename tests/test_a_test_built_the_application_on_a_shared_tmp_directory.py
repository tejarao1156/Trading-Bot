"""No test builds the whole application on a directory every other suite also uses.

``tests/test_venue_halt.py`` built the application three times on fixed
directories -- ``/tmp/tbot-venue-halt-sim``, ``-wb`` and ``-order``. They are the
same three directories for every suite on the machine. Measured on 2 Oct: the
directories held a ``mirror_queue.db`` dated 28 Sep, a ``tbot.sqlite3`` dated
1 Oct and a ``trials.json`` and ``lessons.json`` that were rewritten at 23:11 ET
while other suites ran, and five suites ran at once that night. Two suites that
reached the file together shared one ledger and one lessons file, so a test's
result depended on which other build happened to be running -- and on every
earlier suite's leftovers, because nothing cleaned them.

It is a flake in any mode and a hard blocker for a parallel run that dispatches
by test. The fix is ``tmp_path``; this is the test that fails the build the next
time a literal shared directory is handed to ``build``, so nobody has to remember.

The scan is deliberately about the one pattern that was measured: a LITERAL
string (or an f-string that begins with one) under ``/tmp`` or ``/var`` as the
``TBOT_DATA_DIR`` of a dict passed to ``build(...)``. A variable cannot be
judged from the syntax tree and is not guessed at.
"""
from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SHARED_PREFIXES = ("/tmp/", "/tmp", "/var/", "/var")


def _literal_start(node: ast.expr) -> str | None:
    """The leading literal text of a string or f-string, else ``None``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr) and node.values:
        first = node.values[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
    return None


def shared_directories_handed_to_build(source: str) -> list[tuple[int, str]]:
    """``(line, directory)`` for each ``build({... "TBOT_DATA_DIR": "/tmp/..."})``."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if name != "build" or not node.args:
            continue
        env = node.args[0]
        if not isinstance(env, ast.Dict):
            continue
        for key, value in zip(env.keys, env.values, strict=True):
            if not (isinstance(key, ast.Constant) and key.value == "TBOT_DATA_DIR"):
                continue
            text = _literal_start(value)
            if text is not None and text.startswith(SHARED_PREFIXES):
                found.append((node.lineno, text))
    return found


def test_a_test_built_the_application_on_a_shared_tmp_directory():
    offenders = []
    for path in sorted(TESTS.rglob("*.py")):
        if path.name == Path(__file__).name:
            continue
        try:
            hits = shared_directories_handed_to_build(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue          # a fixture that is not Python 3 source builds nothing
        for line, text in hits:
            offenders.append(f"{path.relative_to(TESTS)}:{line} builds on {text!r}")
    assert not offenders, (
        "a test builds the whole application on a directory every suite on this "
        "machine shares; use tmp_path:\n  " + "\n  ".join(offenders))


def test_the_scan_sees_the_literal_directories_it_was_written_for():
    """Control: the scan is not blind. It reads the exact shape that was in
    ``test_venue_halt.py`` -- a bare literal and one split over two lines -- and an
    f-string that starts with a literal, and passes a ``tmp_path`` expression."""
    bad = '''
from tbot.app import build
def a():
    app = build({"TBOT_DATA_DIR": "/tmp/tbot-venue-halt-sim", "TBOT_DRY_RUN": "true"})
def b():
    app = build({"TBOT_DATA_DIR": "/tmp/tbot-venue-halt-wb",
                 "TBOT_DRY_RUN": "true"}, broker=None)
def c():
    app = build({"TBOT_DATA_DIR": f"/var/tmp/{1}"})
'''
    good = '''
def a(tmp_path):
    app = build({"TBOT_DATA_DIR": str(tmp_path / "x")})
    cfg = load_config({"TBOT_DATA_DIR": "/tmp/not-built"})
'''
    assert [d for _, d in shared_directories_handed_to_build(bad)] == [
        "/tmp/tbot-venue-halt-sim", "/tmp/tbot-venue-halt-wb", "/var/tmp/"]
    assert shared_directories_handed_to_build(good) == []
