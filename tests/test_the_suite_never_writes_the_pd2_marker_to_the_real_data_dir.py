"""N5 of the second verification of W2-RECORDS (21 Nov 2026): a file ``big_moves_nightly.json`` with
``{"last_run_date": "2026-11-19"}`` appeared in the LIVE data folder ``~/.trading-bot/`` at 14:29 ET. Only this branch's code writes
that name. The pass fell back to ``Path.home() / ".trading-bot"`` when its config had no ``data_dir``, and an application built
by a test with the default configuration (``data_dir`` is ``~/.trading-bot`` unless ``TBOT_DATA_DIR`` says otherwise), run past
the close with hunk H9 applied, writes it. Two locks: the module has no fallback (``tests/test_big_moves.py``), and the suite
refuses the write (``tests/conftest.py``, ``_no_test_writes_the_pd2_marker_under_the_real_data_dir``). The real folder is never
touched here: the "real" folder of these tests is a temporary one."""
from __future__ import annotations

import datetime as dt

import pytest

import tests.conftest as suite
from tbot.research import big_moves as bm

STATE = {"last_run_date": dt.date(2026, 11, 19), "attempts": {}}


@pytest.fixture()
def _pd2_real_data_dir(tmp_path):
    """Overrides the conftest fixture of the same name for this module: the 'real' folder of these tests is a temporary one."""
    return tmp_path / "pretend-real" / ".trading-bot"


def test_a_test_wrote_the_marker_into_the_real_data_dir(_pd2_real_data_dir, _no_test_writes_the_pd2_marker_under_the_real_data_dir):
    refused = _no_test_writes_the_pd2_marker_under_the_real_data_dir
    pretend_real = _pd2_real_data_dir
    pretend_real.mkdir(parents=True)
    assert bm._write_state(pretend_real, STATE) is False
    assert bm._write_state(pretend_real / "nested", STATE) is False, "a folder below the real one was written"
    assert not (pretend_real / bm.STATE_FILE).exists() and not (pretend_real / "nested").exists()
    assert refused == [str(pretend_real), str(pretend_real / "nested")]
    refused.clear()                                   # the refusals were the point of this test, not a failure of it


def test_a_marker_in_another_folder_was_not_refused(tmp_path, _no_test_writes_the_pd2_marker_under_the_real_data_dir):
    refused = _no_test_writes_the_pd2_marker_under_the_real_data_dir
    elsewhere = tmp_path / "elsewhere"
    assert bm._write_state(elsewhere, STATE) is True
    assert (elsewhere / bm.STATE_FILE).is_file() and refused == []


def test_a_refused_marker_write_did_not_fail_the_test_that_made_it(tmp_path):
    """The guard's second half: the refusal alone would hide the breach (the write simply does not happen), so the test that
    asked for it must FAIL at teardown, by name. The fixture is driven by hand here: its teardown must raise."""
    raw = suite._no_test_writes_the_pd2_marker_under_the_real_data_dir
    raw = getattr(raw, "__wrapped__", None) or raw._get_wrapped_function()
    real = tmp_path / ".trading-bot"
    patcher = pytest.MonkeyPatch()
    generator = raw(patcher, real)
    try:
        refused = next(generator)
        assert bm._write_state(real, STATE) is False
        assert refused == [str(real)]
        with pytest.raises(AssertionError, match="under the real data folder"):
            next(generator)
    finally:
        patcher.undo()


def test_the_guard_fixture_was_not_autouse(request):
    """N-c of the second verification of W2-RECORDS (mutant N5g survived): nothing pinned that the guard fixture is
    ``autouse=True``. The tests above request it BY NAME, so dropping ``autouse`` left them all green while every
    OTHER test in the suite ran unguarded, which is the exact case the fixture exists for (the marker that reached
    the live ``~/.trading-bot`` at 14:29 ET on 21 Nov 2026). This test asks for neither the guard nor anything that
    names it: it takes only ``request``. If the guard is in the fixture closure of a plain test, it is autouse.

    Two views of the same fact, so one cannot hide a change of the other: the fixture names pytest resolved for THIS
    test, and the decorator in ``tests/conftest.py`` read from its syntax tree."""
    import ast
    import inspect

    name = "_no_test_writes_the_pd2_marker_under_the_real_data_dir"
    assert name in request.fixturenames, f"{name} is not in the fixture closure of a test that did not ask for it"

    tree = ast.parse(inspect.getsource(suite))
    found = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
    assert len(found) == 1, f"{name} must be defined once, at module level, in tests/conftest.py"
    autouse = [kw.value for deco in found[0].decorator_list if isinstance(deco, ast.Call)
               for kw in deco.keywords if kw.arg == "autouse"]
    assert len(autouse) == 1 and isinstance(autouse[0], ast.Constant) and autouse[0].value is True, \
        f"the decorator of {name} must carry autouse=True"


def test_the_guard_names_the_real_folder_from_the_password_database_not_from_home(tmp_path, monkeypatch):
    """A guarded run sets HOME to a temporary folder; the real folder must not follow it."""
    import os
    import pwd

    monkeypatch.setenv("HOME", str(tmp_path / "temporary-home"))
    real = suite.real_data_dir()
    assert real.parts[-1] == ".trading-bot"
    assert str(real.parent) == pwd.getpwuid(os.getuid()).pw_dir
    assert str(tmp_path) not in str(real)


def test_the_real_data_dir_helper_never_creates_anything():
    before = suite.real_data_dir().exists()
    suite.real_data_dir()
    assert suite.real_data_dir().exists() == before


@pytest.mark.parametrize("config", [{}, {"data_dir": ""}])
def test_a_pass_with_no_data_dir_has_no_marker_to_write(config, tmp_path):
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    assert bm.maybe_run_nightly(conn, config, now=dt.datetime(2026, 11, 20, 17, 0, tzinfo=dt.UTC)) is None
