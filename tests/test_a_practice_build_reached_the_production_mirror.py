"""A scratch ``build(env)`` reached the production Postgres (AC-1, C2-F3).

D12 (25 Nov 2026): the second half of this file, which guarded the model layer's reach to OpenRouter
(the agent panel's key and its model-list fetch), went with that layer. The Postgres and the venue
halves stay.

``build`` reads its configuration from the ``env`` it is given -- the service
passes ``None`` and gets ``os.environ``; a test or a practice run passes a
dict and expects to reach nothing. Two credentials ignored that argument and
read ``os.environ`` directly: ``PostgresMirror`` read ``SUPABASE_DB_URL`` and
``_build_agents`` read ``OPENROUTER_API_KEY``. Because ``build`` also runs
``load_dotenv()``, which fills ``os.environ`` from the operator's ``.env``, a
practice run with a blank ``env`` connected to the production mirror, ran the
settings seed there, and fetched OpenRouter's model list. Checkpoint 2
(2026-09-28) measured it: 65 settings read, 22 web requests, no order.

A third reader had the same shape: ``_live_broker(os.environ, ...)`` took the
Webull paper credentials from the process environment instead of the merged
one ``build`` uses for every other reader.

Every test poisons ``os.environ`` on purpose, so passing depends on ``build``
honouring its argument and not on the test machine having no ``.env``. Nothing
here may dial out: the dial-out points are replaced by spies.
"""
import pytest

from tbot import app as tbot_app
from tbot.storage.postgres import PostgresMirror

POISON_DB = "postgresql://poison:pw@production-host.invalid:6543/postgres"
SCRATCH_DB = "postgresql://scratch:pw@scratch-host.invalid:6543/postgres"


@pytest.fixture()
def spies(monkeypatch):
    """Replace every dial-out with a recorder, and poison the process env."""
    seen = {"dsn": []}

    real_init = PostgresMirror.__post_init__

    def post_init(self):
        real_init(self)
        seen["dsn"].append(self.dsn if self.enabled else None)

    monkeypatch.setattr(PostgresMirror, "__post_init__", post_init)
    # A connection attempt is a network call; it is never made.
    monkeypatch.setattr(PostgresMirror, "connect", lambda self: False)

    monkeypatch.setenv("SUPABASE_DB_URL", POISON_DB)
    return seen


def _scratch(tmp_path, **extra):
    return {"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true",
            "TBOT_SQLITE_PATH": str(tmp_path / "tbot.sqlite3"), **extra}


def test_a_practice_build_reached_the_production_mirror(tmp_path, spies):
    """A scratch env with no database URL builds a mirror that is OFF, even
    though ``os.environ`` holds a production one."""
    a = tbot_app.build(_scratch(tmp_path))
    try:
        assert spies["dsn"] == [None], (
            f"a build given a blank env constructed a mirror on {spies['dsn']}: "
            f"the production database was reached from a practice run")
        assert a.mirror.enabled is False
        assert not a.mirror.dsn
    finally:
        a.close()


def test_a_scratch_envs_own_credentials_are_the_ones_used(tmp_path, spies):
    """The other direction: the argument is honoured, not ignored the other way.
    The scratch env's database is used, and the poisoned process value is not."""
    a = tbot_app.build(_scratch(tmp_path, SUPABASE_DB_URL=SCRATCH_DB))
    try:
        assert spies["dsn"] == [SCRATCH_DB]
    finally:
        a.close()


def test_the_service_path_still_reads_the_process_environment(
        tmp_path, spies, monkeypatch):
    """Requirement zero: ``build()`` with no argument -- the only caller in
    ``main`` -- is unchanged. ``os.environ`` (with ``.env`` merged in) supplies
    the database, exactly as before."""
    for k, v in _scratch(tmp_path).items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(tmp_path)          # no `.env` here to merge in
    a = tbot_app.build()
    try:
        assert spies["dsn"] == [POISON_DB]
    finally:
        a.close()


def test_the_venue_credentials_come_from_the_env_build_was_given(
        tmp_path, spies, monkeypatch):
    """``_live_broker`` was handed ``os.environ`` while every other reader got
    the merged env. Armed, with paper credentials only in the PROCESS
    environment, a blank scratch env must arm nothing."""
    handed: list = []

    def spy(env, *, armed, protective=False,
            session_scoped_protective_coid=False):
        handed.append(dict(env))
        return None

    monkeypatch.setattr(tbot_app, "_live_broker", spy)
    monkeypatch.setattr(tbot_app, "_WEBULL_ARMED_AT_START", True)
    monkeypatch.setenv("WEBULL_APP_KEY_PAPER", "process-only-paper-key-value")
    a = tbot_app.build(_scratch(tmp_path))
    try:
        assert len(handed) == 1
        assert "WEBULL_APP_KEY_PAPER" not in handed[0], (
            "the venue's credentials were read from the process environment, "
            "not from the env this build was given")
        assert handed[0].get("TBOT_DATA_DIR") == str(tmp_path)
    finally:
        a.close()
