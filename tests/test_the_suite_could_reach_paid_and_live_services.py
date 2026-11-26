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
calling a paid vendor, or handing real paper keys to code under test. (`PYTH`
was one of them until P1, 26 Nov 2026 removed the Pyth source; it is still
blanked, with nothing left to read it.)

Each test below reproduces the mechanism exactly: write an operator-shaped
`.env`, call the bot's own `load_dotenv` (never python-dotenv, which this repo
does not use for this path) exactly as `build()` does, and show the value a
test would see is still the empty string the isolation fixture set it to, and
that the reader downstream still reports "nothing here" rather than a value.
"""
import os

from tests.conftest import (
    KNOWN_UNSHAPED_CREDENTIAL_ALIASES,
    config_derived_env_override_names,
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
    no `TBOT_ALLOW_` prefix, and `PYTH_API_KEY`, which has the shape but no
    literal in `src` since P1 -- could quietly drop out of the hand-kept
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


def test_the_protective_orders_arm_switch_was_not_blanked_in_tests(tmp_path):
    """A test that builds the app must never inherit a live protective-orders
    arm switch from the operator's `.env`, however the switch got there.

    Found on review of F1 (FU-1, BLOCKING): `TBOT_PROTECTIVE_ORDERS_ENABLED`
    is generated at runtime by `config.py`'s
    `ENV_OVERRIDES = {f"TBOT_{key.upper()}": key for key in DEFAULTS}` -- it
    never exists as a literal string in `src/tbot`, so
    `credential_shaped_env_names_read_under`'s AST scan structurally cannot
    find it, and it also has no `*_KEY`/`*_SECRET`/`*_TOKEN`/`*_URL`/
    `*_ENDPOINT`/`*_ACCOUNT_ID` shape and no `TBOT_ALLOW_` prefix, so it would
    not have been found even if it were a literal. `broker/webull.py`'s
    `protective_orders_armed()` and `engine.py` both gate real
    protective-sell-order submission on `config.get("protective_orders_enabled",
    False)`, independent of which broker `build()` constructed -- so a test or
    replay that builds the app against an operator-shaped `.env` with this set
    would get an engine armed to submit real orders through whatever broker
    it did construct.

    This reproduces the mechanism exactly, the same as every test above: write
    an operator-shaped `.env`, call the bot's own `load_dotenv` exactly as
    `build()` does, and show `load_config()` -- the same function `build()`
    calls -- still reports the switch off.
    """
    from tbot.config import load_config
    from tbot.storage.postgres import load_dotenv

    env_file = tmp_path / ".env"
    env_file.write_text("TBOT_PROTECTIVE_ORDERS_ENABLED=1\n")
    load_dotenv(env_file)

    assert os.environ.get("TBOT_PROTECTIVE_ORDERS_ENABLED") == "", (
        f"TBOT_PROTECTIVE_ORDERS_ENABLED="
        f"{os.environ.get('TBOT_PROTECTIVE_ORDERS_ENABLED')!r} after a "
        "load_dotenv() a test's own build would make -- a test could arm "
        "real protective order submission")

    cfg = load_config()
    assert cfg["protective_orders_enabled"] is False, (
        "a test could still build an engine armed to submit real protective "
        "orders")


def test_a_dynamically_generated_env_override_name_was_not_blanked_in_tests():
    """A credential- or endpoint-shaped `tbot.config.ENV_OVERRIDES` name must
    be blanked, not only the ones that happen to be written as a literal
    string.

    Found on review of F1 (FU-1, MAJOR): `ENV_OVERRIDES` builds a `TBOT_<KEY>`
    name for every key in `DEFAULTS` from `f"TBOT_{key.upper()}"` -- a
    dict-comprehension, never a literal -- so `credential_shaped_env_names_
    read_under`'s literal-string AST scan is structurally blind to the whole
    class, whatever the key is named. `TBOT_SUPABASE_URL` (from the
    `supabase_url` key, which `storage/config_table.py`'s own `NEVER_SHARED`
    set already classifies as a credential) is a concrete, `_URL`-shaped
    instance of a name the scan cannot find today. This reads the generator
    itself, the same way the scan-based names are re-derived every session,
    rather than asserting on this one name and leaving the next
    credential-shaped `DEFAULTS` key to repeat the gap.
    """
    from tbot.storage.postgres import load_dotenv

    names = config_derived_env_override_names()
    assert "TBOT_SUPABASE_URL" in names, (
        "a credential-shaped ENV_OVERRIDES name was not derived from "
        f"tbot.config.DEFAULTS: {sorted(names)}")

    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / ".env"
        env_file.write_text(
            "".join(f"{name}=live-value-not-a-test-value\n"
                    for name in sorted(names)))
        load_dotenv(env_file)

    for name in sorted(names):
        assert os.environ.get(name) == "", (
            f"{name}={os.environ.get(name)!r} after a load_dotenv() a "
            "test's own build would make -- an operator .env value could "
            "reach a test through a config key nothing blanks by name")


def test_a_false_default_config_key_arms_from_an_inherited_dotenv(tmp_path):
    """Any switch that ships `False` in `tbot.config.DEFAULTS` must come back
    `False` after a build's own `load_dotenv()` runs against a file that sets
    it -- whatever the key is named, not only `protective_orders_enabled`.

    Companion to the two tests above: this is the general form of the
    protective-orders case, checked against every `DEFAULTS` key that ships
    `False` today (derived from source, not named here), so a future arm
    switch that also ships `False` is covered the moment it is added, without
    anyone updating this test.
    """
    from tbot.config import DEFAULTS, ENV_OVERRIDES, load_config
    from tbot.storage.postgres import load_dotenv

    false_by_default = {key for key, default in DEFAULTS.items()
                         if default is False}
    assert "protective_orders_enabled" in false_by_default

    env_file = tmp_path / ".env"
    env_file.write_text("".join(
        f"{env_name}=1\n" for env_name, key in ENV_OVERRIDES.items()
        if key in false_by_default))
    load_dotenv(env_file)

    cfg = load_config()
    for key in false_by_default:
        assert cfg[key] is False, (
            f"{key} armed from an inherited .env a test's own build would "
            "make, although it ships off by default")


def test_a_credential_shaped_config_key_stays_overridable_in_tests():
    """`config_derived_env_override_names` must not swallow the whole
    `ENV_OVERRIDES` set -- only the credential-shaped or false-by-default
    names -- so a test that proves `.env` reaches an ordinary setting through
    `build()` keeps working.

    Named after the mistake: the first version of the FU-1 fix blanked every
    name `ENV_OVERRIDES` generates, unconditionally. That passed every test in
    this file and broke two elsewhere --
    `tests/test_app.py::test_build_writes_the_operators_dotenv_into_the_process_environment`
    and its neighbour -- because `TBOT_COMMISSION_PER_CONTRACT` (default
    `0.0`, no credential shape, not false-by-default) was blanked to `""`
    before `build()`'s own `load_dotenv()` ran, and `load_dotenv` only fills
    an *absent* name, so the `.env` line those tests write was never applied.
    """
    names = config_derived_env_override_names()
    assert "TBOT_COMMISSION_PER_CONTRACT" not in names, (
        "an ordinary numeric setting was swept into the blanked set, which "
        "would silently defeat any test proving .env reaches it through "
        "build()")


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
