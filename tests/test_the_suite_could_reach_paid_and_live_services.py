"""The suite could reach paid and live services (F1, `SIDE-tests-load-real-
credentials`).

`tests/conftest.py` blanked `TBOT_ALLOW_WEBULL` and some Webull switches,
`OPENROUTER_API_KEY` and the `SUPABASE_*` names -- a hand-picked list. The
operator's `.env` also defines `DATABENTO`, `PYTH`, `MARKETDATA_API_TOKEN`,
`TBOT_ALLOW_MARKETDATA`, `TBOT_ALLOW_WEBULL_PAPER`, `TBOT_WEBULL_QUOTES`,
`WEBULL_APP_KEY_PAPER`, `WEBULL_APP_SECRET_PAPER`, `WEBULL_ACCOUNT_ID_PAPER`,
`WEBULL_ENDPOINT_PAPER`, `WEBULL_DATA_APP_KEY`, `WEBULL_DATA_APP_SECRET` and
`WEBULL_DATA_ENDPOINT`, and grep found no blanking of most of these. `build()`
calls `load_dotenv()`, which fills every name that is *absent*, so a test that
builds the app could pick up a real key -- spending the Databento budget,
calling Pyth, or handing real paper keys to code under test.

Each test below reproduces the mechanism exactly: write an operator-shaped
`.env`, call the bot's own `load_dotenv` (never python-dotenv, which this repo
does not use for this path) exactly as `build()` does, and show the value a
test would see is still the empty string the isolation fixture set it to, and
that the reader downstream still reports "nothing here" rather than a value.
"""
import os

from tests.conftest import (
    KNOWN_UNSHAPED_CREDENTIAL_ALIASES,
    credential_shaped_env_names_read_under,
)


def test_a_test_could_spend_the_databento_budget(tmp_path):
    """A test that builds the app must never see a real Databento key or arm
    switch, however the operator's `.env` spells the key.

    `tbot.data.databento.api_key` accepts both `DATABENTO_API_KEY` and the
    bare `DATABENTO` the operator's file actually used first; both must come
    back empty, and both readers must report "off"/"none" after a build's own
    `load_dotenv()` runs against a file that sets them.
    """
    from tbot.data.databento import allow_databento, api_key
    from tbot.storage.postgres import load_dotenv

    env_file = tmp_path / ".env"
    env_file.write_text(
        "DATABENTO_API_KEY=db-live-secret-not-a-test-value\n"
        "DATABENTO=db-legacy-alias-secret-not-a-test-value\n"
        "TBOT_ALLOW_DATABENTO=1\n"
    )
    load_dotenv(env_file)

    for name in ("DATABENTO_API_KEY", "DATABENTO", "TBOT_ALLOW_DATABENTO"):
        assert os.environ.get(name) == "", (
            f"{name}={os.environ.get(name)!r} after a load_dotenv() a "
            "test's own build would make -- a test could spend real money")

    assert api_key() is None, "a test could still read a real Databento key"
    assert allow_databento(os.environ) is False, (
        "a test could still spend against the Databento budget")


def test_a_test_could_read_the_real_paper_trading_keys(tmp_path):
    """A test that builds the app must never see the venue's real paper
    trading credentials, however the operator's `.env` sets them.

    `webull_credentials` is `webull.py`'s one reader (design §11.1); it must
    return `None` -- never a partial set built from three real values and one
    blank -- after a build's own `load_dotenv()` runs against a file that sets
    all four `_PAPER` names.
    """
    from tbot.broker.webull import webull_credentials
    from tbot.storage.postgres import load_dotenv

    env_file = tmp_path / ".env"
    env_file.write_text(
        "WEBULL_APP_KEY_PAPER=paper-key-not-a-test-value\n"
        "WEBULL_APP_SECRET_PAPER=paper-secret-not-a-test-value\n"
        "WEBULL_ACCOUNT_ID_PAPER=1234567\n"
        "WEBULL_ENDPOINT_PAPER=api.webull.com\n"
    )
    load_dotenv(env_file)

    for name in ("WEBULL_APP_KEY_PAPER", "WEBULL_APP_SECRET_PAPER",
                 "WEBULL_ACCOUNT_ID_PAPER", "WEBULL_ENDPOINT_PAPER"):
        assert os.environ.get(name) == "", (
            f"{name}={os.environ.get(name)!r} after a load_dotenv() a "
            "test's own build would make -- a test could trade paper on a "
            "real account")

    assert webull_credentials(os.environ) is None, (
        "a test could still read the real paper trading keys")


def test_a_new_credential_name_was_not_blanked_in_tests(tmp_path):
    """The fixture's blank set is derived from a scan of `src/tbot`, not a
    hand list, so a new credential cannot be added without being blanked.

    Two ways this could regress, checked separately: the scan itself could
    stop finding a brand-new credential-shaped name (checked against a fresh,
    synthetic `src/tbot`-shaped tree, so this does not depend on what today's
    real source happens to contain); or the two names the scan structurally
    cannot find -- `DATABENTO` and `PYTH`, real credentials with no
    `*_KEY`/`*_SECRET`/`*_TOKEN`/`*_URL`/`*_ENDPOINT`/`*_ACCOUNT_ID*` shape and
    no `TBOT_ALLOW_` prefix -- could quietly drop out of the hand-kept
    exception list.
    """
    fake_root = tmp_path / "tbot"
    fake_root.mkdir()
    (fake_root / "new_vendor.py").write_text(
        "import os\n"
        "\n"
        "\n"
        "def read_it():\n"
        '    return os.environ.get("BRAND_NEW_VENDOR_API_KEY")\n')

    found = credential_shaped_env_names_read_under(fake_root)
    assert "BRAND_NEW_VENDOR_API_KEY" in found, (
        "a new credential-shaped name added under src/tbot was not found by "
        f"the scan: {sorted(found)}")

    for name in KNOWN_UNSHAPED_CREDENTIAL_ALIASES:
        assert os.environ.get(name) == "", (
            f"{name}={os.environ.get(name)!r}: a real credential alias the "
            "scan cannot find by shape was not in the fixture's hand-kept "
            "exception list")


def test_the_suite_could_write_to_the_production_mirror(tmp_path):
    """A test that builds the app must never reach the operator's real
    Postgres mirror, however the operator's `.env` sets `SUPABASE_DB_URL`.

    `PostgresMirror()` with no explicit DSN reads `SUPABASE_DB_URL` off
    `os.environ` in `__post_init__` and disables itself when that is blank.
    It must still disable itself after a build's own `load_dotenv()` runs
    against a file that sets a real-shaped DSN and service key -- grepped
    first (`SUPABASE`, `production_mirror`) and no existing test calls
    `load_dotenv` against an operator-shaped file to prove this survives it;
    `test_a_missing_connection_string_disables_the_mirror_quietly` only proves
    the unset case, with `monkeypatch.delenv`, never a set-then-blanked one.
    """
    from tbot.storage.postgres import PostgresMirror, load_dotenv

    env_file = tmp_path / ".env"
    env_file.write_text(
        "SUPABASE_DB_URL=postgresql://u:p@real-production-host:6543/postgres\n"
        "SUPABASE_SERVICE_KEY=real-service-key-not-a-test-value\n"
    )
    load_dotenv(env_file)

    assert os.environ.get("SUPABASE_DB_URL") == "", (
        f"SUPABASE_DB_URL={os.environ.get('SUPABASE_DB_URL')!r} after a "
        "load_dotenv() a test's own build would make -- a test could issue "
        "DDL or a DELETE against production")
    assert os.environ.get("SUPABASE_SERVICE_KEY") == ""

    mirror = PostgresMirror()
    assert mirror.dsn is None
    assert mirror.enabled is False, (
        "a test could still write to the production Postgres mirror")
