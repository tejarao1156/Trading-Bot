"""Design §11.1 (2026-09-24 evening): the paper venue reads ONLY the `_PAPER`
credential names.

Most of §11.1's regression coverage lives beside the code it changed:
`tests/test_a_file_could_point_the_paper_adapter_at_a_real_market.py` (the
structural sandbox-only invariant, and `test_a_legacy_webull_key_was_read_
for_paper_trading`, the exact mistake named in the design) and the updated
`_CREDS` in `tests/test_broker_registry.py`. This file covers what is left:
the data-keys-can-never-reach-trading test the design names explicitly, and
the once-at-boot legacy-name warning.
"""
from __future__ import annotations

import logging
import pathlib

import pytest

from tbot.broker.webull import (
    LEGACY_TRADING_ENV_NAMES,
    PAPER_ACCOUNT_ID_ENV,
    PAPER_APP_KEY_ENV,
    PAPER_APP_SECRET_ENV,
    legacy_trading_env_names_present,
    webull_credentials,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]


# ---------------------------------------------------- only the _PAPER names
def test_only_the_paper_names_build_credentials():
    creds = webull_credentials({
        PAPER_APP_KEY_ENV: "k", PAPER_APP_SECRET_ENV: "s",
        PAPER_ACCOUNT_ID_ENV: "a",
    })
    assert creds is not None
    assert creds["app_key"] == "k"


@pytest.mark.parametrize("missing", [
    PAPER_APP_KEY_ENV, PAPER_APP_SECRET_ENV, PAPER_ACCOUNT_ID_ENV,
])
def test_a_partial_paper_credential_set_builds_nothing(missing):
    full = {PAPER_APP_KEY_ENV: "k", PAPER_APP_SECRET_ENV: "s",
            PAPER_ACCOUNT_ID_ENV: "a"}
    del full[missing]
    assert webull_credentials(full) is None


def test_the_data_keys_could_ever_reach_the_trading_venue():
    """§11.1's named test: the market-data pair must never be read by
    anything on the trading path. Two proofs, one AST-adjacent (grep, the
    same technique `test_exactly_one_place_in_the_live_path_reads_this_
    module` uses) and one behavioural (the data pair alone builds no
    credentials, however it is spelled)."""
    # A bare mention in prose (this runbook-adjacent module explains WHY the
    # data pair is separate) is fine; an actual READ of it -- `env.get(...)`,
    # `env[...]`, or a bare quoted key used as a lookup -- is not.
    read_patterns = ('.get("WEBULL_DATA_APP_KEY")', ".get('WEBULL_DATA_APP_KEY')",
                     '["WEBULL_DATA_APP_KEY"]', "['WEBULL_DATA_APP_KEY']",
                     '.get("WEBULL_DATA_APP_SECRET")',
                     ".get('WEBULL_DATA_APP_SECRET')",
                     '["WEBULL_DATA_APP_SECRET"]', "['WEBULL_DATA_APP_SECRET']")
    for path in ("src/tbot/broker/webull.py", "src/tbot/broker/registry.py"):
        src = (ROOT / path).read_text()
        for pattern in read_patterns:
            assert pattern not in src, (
                f"{path} reads the market-data key ({pattern}); only "
                "tbot.data.webull_quotes may")

    data_only = {"WEBULL_DATA_APP_KEY": "dk", "WEBULL_DATA_APP_SECRET": "ds",
                "WEBULL_DATA_ENDPOINT": "api.webull.com"}
    assert webull_credentials(data_only) is None

    from tbot.app import _live_broker
    assert _live_broker(data_only, armed=True) is None


# --------------------------------------------------- legacy names, ignored
@pytest.mark.parametrize("legacy_env", [
    {"WEBULL_APP_KEY": "old"},
    {"WEBULL_APP_SECRET": "old"},
    {"WEBULL_ACCOUNT_ID": "old"},
    {"WEBULL_ENDPOINT": "api.sandbox.webull.com"},
])
def test_legacy_trading_env_names_present_names_every_one_set(legacy_env):
    assert legacy_trading_env_names_present(legacy_env) == tuple(legacy_env)


def test_legacy_trading_env_names_present_ignores_blank_and_absent():
    assert legacy_trading_env_names_present({}) == ()
    assert legacy_trading_env_names_present({"WEBULL_APP_KEY": "   "}) == ()
    assert legacy_trading_env_names_present({"WEBULL_APP_KEY": ""}) == ()


def test_a_legacy_name_present_alongside_the_paper_names_is_still_ignored():
    """A legacy plain name being present must not make `webull_credentials`
    prefer it, fall back to it, or otherwise let it participate -- only its
    ABSENCE-as-a-fact is reportable, via `legacy_trading_env_names_present`,
    never its value."""
    env = {"WEBULL_APP_KEY": "legacy-key-must-be-ignored",
          PAPER_APP_KEY_ENV: "paper-key", PAPER_APP_SECRET_ENV: "s",
          PAPER_ACCOUNT_ID_ENV: "a"}
    creds = webull_credentials(env)
    assert creds is not None
    assert creds["app_key"] == "paper-key"
    assert legacy_trading_env_names_present(env) == ("WEBULL_APP_KEY",)


def _logged_during(build_call):
    """A handler on `tbot.app`'s own logger, not `caplog`: `configure_logging`
    (called inside `build`) runs `basicConfig(force=True)`, which removes
    every root handler including caplog's, so a suite in which anything has
    already called it captures nothing through caplog here. See the identical
    note in `tests/test_app.py` beside
    `test_a_changed_default_reached_nothing_and_nothing_said_so`."""
    said: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: said.append(record.getMessage())
    # `app.py` logs on the PACKAGE logger, `logging.getLogger("tbot")`, not
    # `logging.getLogger(__name__)` -- pin that here rather than guess it.
    log = logging.getLogger("tbot")
    log.addHandler(handler)
    try:
        app = build_call()
    finally:
        log.removeHandler(handler)
    return app, said


def test_legacy_webull_trading_keys_were_read_silently(tmp_path):
    """The mistake this guards: a switch (here, a credential NAME) that used
    to matter silently stopped mattering, and nothing said so. `build` must
    log a WARNING, once, naming every legacy name still set."""
    from tbot.app import build

    env = {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
          "WEBULL_APP_KEY": "old-key", "WEBULL_ACCOUNT_ID": "old-acct"}
    app, said = _logged_during(lambda: build(env))
    try:
        msg = " ".join(said)
        assert "WEBULL_APP_KEY" in msg and "WEBULL_ACCOUNT_ID" in msg
        assert "ignored" in msg.lower()
        assert PAPER_APP_KEY_ENV in msg
    finally:
        app.close()


def test_no_legacy_names_present_logs_nothing_about_them(tmp_path, real_long_term_entry_gate):
    # 6 Dec 2026 (G-W fix round 1): the suite holds `long_term_entry_gate` at `legacy_1m` (the old one-minute rule), and with that value the
    # entry-gate boot line says "legacy_1m". That word is a VALUE of a new key, not a legacy credential name, and the shipped default
    # (`multi_tf`) writes no such word. This test reads the shipped boot, so it asks for the shipped default; the check below is not weakened.
    from tbot.app import build

    env = {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"}
    app, said = _logged_during(lambda: build(env))
    try:
        msg = " ".join(said)
        assert "legacy" not in msg.lower()
    finally:
        app.close()


def test_legacy_trading_env_names_pins_the_exact_four():
    """A named constant, not re-typed at each call site -- pin it so a future
    edit to the list is deliberate."""
    assert LEGACY_TRADING_ENV_NAMES == (
        "WEBULL_APP_KEY", "WEBULL_APP_SECRET", "WEBULL_ACCOUNT_ID",
        "WEBULL_ENDPOINT")
