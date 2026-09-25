"""F2.2 (design §11.1, WB-4 verifier N3): the scripts "move together" with
:func:`tbot.broker.webull.webull_credentials`, the one reader.

``scripts/webull_preview.py`` already read the correct ``_PAPER`` names
through that function; only its own printed error message still named the
legacy plain ones. ``scripts/compare_webull_chain.py --use-trading-
credentials`` read the legacy plain names (``WEBULL_APP_KEY``,
``WEBULL_APP_SECRET``, ``WEBULL_ENDPOINT``) directly off ``os.environ``,
bypassing that reader entirely -- harmless on this host (it is a sandbox data
probe, never an order path), but it no longer worked once the operator's
``.env`` was renamed to the ``_PAPER`` names, and a second, divergent
credential reader is exactly the kind of drift design §11.1 exists to
prevent.

A source scan, not an import-and-inspect: the mistake is a literal
``os.environ`` read of one of these names anywhere under ``scripts/``, so the
test reads the scripts' own source the same way
``tests/test_webull_chain_safety.py`` already reads ``webull_chain.py``'s.
"""
from __future__ import annotations

import ast
import importlib.util
import pathlib
import sys

from tbot.broker.webull import LEGACY_TRADING_ENV_NAMES

# Anchored on this test file's own location (FU-2 round-1 verifier N3), never
# a bare relative path: `pathlib.Path("scripts")` resolves against the
# process's current working directory, not the repo root, so running the
# suite from anywhere other than the repo root (`tests/`, a CI step that
# `cd`s first, ...) made `glob("*.py")` yield zero files -- and the scan
# below passes vacuously on an empty `offenders` dict either way, "catching"
# nothing while looking green.
SCRIPTS_DIR = pathlib.Path(__file__).resolve().parents[1] / "scripts"


def _legacy_env_reads(path: pathlib.Path) -> set[str]:
    """Every legacy trading-credential name this file reads directly off
    ``os.environ`` -- ``os.environ.get("NAME")``, ``os.environ["NAME"]`` or
    ``os.getenv("NAME")`` -- never a name merely mentioned in a string
    (a docstring or a warning message naming the variable an operator should
    NOT use is not a read)."""
    tree = ast.parse(path.read_text())
    legacy = set(LEGACY_TRADING_ENV_NAMES)
    found: set[str] = set()

    def _const_str(node: ast.AST) -> str | None:
        return node.value if isinstance(node, ast.Constant) and isinstance(
            node.value, str) else None

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            is_environ_get = (
                isinstance(func, ast.Attribute) and func.attr == "get"
                and isinstance(func.value, ast.Attribute)
                and func.value.attr == "environ")
            is_getenv = (
                isinstance(func, ast.Attribute) and func.attr == "getenv")
            if (is_environ_get or is_getenv) and node.args:
                name = _const_str(node.args[0])
                if name in legacy:
                    found.add(name)
        elif isinstance(node, ast.Subscript):
            value = node.value
            if isinstance(value, ast.Attribute) and value.attr == "environ":
                name = _const_str(node.slice)
                if name in legacy:
                    found.add(name)
    return found


def test_a_script_read_the_legacy_trading_names():
    """No file under ``scripts/`` reads ``WEBULL_APP_KEY``,
    ``WEBULL_APP_SECRET``, ``WEBULL_ACCOUNT_ID`` or ``WEBULL_ENDPOINT``
    directly off the environment; every one goes through
    :func:`tbot.broker.webull.webull_credentials`.

    Mutation: reverting ``scripts/compare_webull_chain.py``'s
    ``--use-trading-credentials`` branch to
    ``os.environ.get("WEBULL_APP_KEY", "")`` (its pre-F2.2 form) makes this
    fail."""
    scanned = sorted(SCRIPTS_DIR.glob("*.py"))
    assert scanned, (
        f"{SCRIPTS_DIR} yielded no .py files -- this scan would pass "
        "vacuously, proving nothing; see "
        "test_the_script_scan_passed_with_nothing_scanned")
    offenders: dict[str, set[str]] = {}
    for path in scanned:
        legacy = _legacy_env_reads(path)
        if legacy:
            offenders[str(path)] = legacy
    assert not offenders, (
        f"{offenders} -- these must read WEBULL_APP_KEY_PAPER, "
        "WEBULL_APP_SECRET_PAPER, WEBULL_ACCOUNT_ID_PAPER and "
        "WEBULL_ENDPOINT_PAPER through webull_credentials(), the one reader")


def test_the_script_scan_passed_with_nothing_scanned():
    """FU-2 round-1 verifier N3: ``SCRIPTS_DIR = pathlib.Path("scripts")``
    was relative, so it resolved against the process's current working
    directory rather than the repo root. Run from ``tests/`` (or any
    directory other than the repo root), ``SCRIPTS_DIR.glob("*.py")`` yielded
    zero files, and ``test_a_script_read_the_legacy_trading_names`` passed
    with an empty ``offenders`` dict -- the scan caught nothing because it
    scanned nothing, and looked green regardless.

    This test is independent of the process's current working directory: it
    proves ``SCRIPTS_DIR`` itself always resolves to a real directory with at
    least one ``.py`` file in it, however the suite was invoked.

    Mutation: reverting ``SCRIPTS_DIR`` to the bare relative
    ``pathlib.Path("scripts")`` makes the ``is_absolute()`` assertion fail
    immediately -- even though, run from the repo root (the common case,
    pytest's default), the file-count assertion right after it would still
    pass, exactly how the mistake stayed invisible before: a bare relative
    path is one `cwd` change away from silently scanning nothing again, and
    only asserting "at least one file" can never catch that by itself."""
    assert SCRIPTS_DIR.is_absolute(), (
        f"{SCRIPTS_DIR} is not anchored -- a relative scripts directory "
        "resolves against the process's current working directory, and a "
        "scan of zero files still passes")
    scanned = list(SCRIPTS_DIR.glob("*.py"))
    assert scanned, (
        f"{SCRIPTS_DIR} contains no .py files to scan -- "
        "test_a_script_read_the_legacy_trading_names would pass vacuously")


def test_the_legacy_names_pinned_here_are_the_four_the_broker_refuses():
    """This test's own claim is only as good as the list it scans for. Pin
    it against :data:`tbot.broker.webull.LEGACY_TRADING_ENV_NAMES` directly
    (the import above) rather than a second, hand-typed copy that could
    silently drift from the broker's own list."""
    assert set(LEGACY_TRADING_ENV_NAMES) == {
        "WEBULL_APP_KEY", "WEBULL_APP_SECRET", "WEBULL_ACCOUNT_ID",
        "WEBULL_ENDPOINT",
    }


def _load_preview():
    # Registered in sys.modules before exec, matching
    # test_webull_preview_certifies_only_what_it_measured.py's own `_load`:
    # the script defines dataclasses, which resolve annotations through
    # `sys.modules[cls.__module__]`.
    script = SCRIPTS_DIR / "webull_preview.py"
    spec = importlib.util.spec_from_file_location(
        "webull_preview_credential_names", script)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_preview_message_named_the_legacy_trading_variables(
        monkeypatch, capsys):
    """FU-2 round-1 verifier N2: ``test_a_script_read_the_legacy_trading_
    names`` above is a source scan over ``os.environ`` reads by design
    (F2.2's own scope), so it cannot see a *message* that still names the
    legacy variables even after the code was changed to read the ``_PAPER``
    ones. Mutation M9 in that verifier's report confirmed it: reverting
    ``webull_preview.py``'s no-credentials message to the legacy names
    survived every test the design's own F2.2 list asked for.

    Mutation: reverting the message in ``webull_preview.py``'s ``main`` back
    to "WEBULL_APP_KEY, WEBULL_APP_SECRET and WEBULL_ACCOUNT_ID must all be
    set" (its pre-F2.2 form) makes this fail."""
    for name in ("WEBULL_APP_KEY_PAPER", "WEBULL_APP_SECRET_PAPER",
                "WEBULL_ACCOUNT_ID_PAPER", "WEBULL_ENDPOINT_PAPER",
                "WEBULL_APP_KEY", "WEBULL_APP_SECRET", "WEBULL_ACCOUNT_ID",
                "WEBULL_ENDPOINT"):
        monkeypatch.delenv(name, raising=False)

    preview = _load_preview()
    # Never let a real .env fill the names just cleared above (CLAUDE.md, F1:
    # "the suite runs with no real credential ... whatever the host's .env
    # holds").
    monkeypatch.setattr(preview, "load_dotenv", lambda *a, **k: None)

    rc = preview.main([])

    assert rc == preview.EXIT_NO_CREDENTIALS, (
        "this scenario needs the no-credentials path, or it proves nothing")
    out = capsys.readouterr().out
    assert ("WEBULL_APP_KEY_PAPER, WEBULL_APP_SECRET_PAPER and "
            "WEBULL_ACCOUNT_ID_PAPER must all be set") in out, (
        f"the no-credentials message did not name the _PAPER trading "
        f"variables an operator must actually set: {out!r}")
