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
import pathlib

from tbot.broker.webull import LEGACY_TRADING_ENV_NAMES

SCRIPTS_DIR = pathlib.Path("scripts")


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
    offenders: dict[str, set[str]] = {}
    for path in sorted(SCRIPTS_DIR.glob("*.py")):
        legacy = _legacy_env_reads(path)
        if legacy:
            offenders[str(path)] = legacy
    assert not offenders, (
        f"{offenders} -- these must read WEBULL_APP_KEY_PAPER, "
        "WEBULL_APP_SECRET_PAPER, WEBULL_ACCOUNT_ID_PAPER and "
        "WEBULL_ENDPOINT_PAPER through webull_credentials(), the one reader")


def test_the_legacy_names_pinned_here_are_the_four_the_broker_refuses():
    """This test's own claim is only as good as the list it scans for. Pin
    it against :data:`tbot.broker.webull.LEGACY_TRADING_ENV_NAMES` directly
    (the import above) rather than a second, hand-typed copy that could
    silently drift from the broker's own list."""
    assert set(LEGACY_TRADING_ENV_NAMES) == {
        "WEBULL_APP_KEY", "WEBULL_APP_SECRET", "WEBULL_ACCOUNT_ID",
        "WEBULL_ENDPOINT",
    }
