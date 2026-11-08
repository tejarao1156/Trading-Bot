"""A4 (8 Nov 2026; audit 2026-11-07 section 3.5), named after the mistake:

`bump_parameter_version` had zero operational callers anywhere, and `config_sync.py` -- the
tool an operator actually uses to apply a promoted parameter-tuner nudge -- never referenced
`tier_promotion` at all. The first time anyone promoted a tuned parameter,
`strategy_outcomes_since_version` would have kept mixing pre-change and post-change results
forever: the point-in-time leak CLAUDE.md section 5 exists to prevent, running forward instead
of backward.

These tests prove `--set`-ing one of a strategy's own tunable keys bumps that strategy's
parameter version in the SAME run, and that setting an unrelated key does not spuriously bump
anything.
"""
import json

from tbot.learning.tier_promotion import current_parameter_version
from tbot.storage import config_sync
from tbot.storage.db import connect, migrate

TUNABLE_KEY = "macd_rsi_rsi_low"   # TUNABLE_KEYS["macd_rsi"]; bounds (10.0, 45.0)
UNRELATED_KEY = "capital"          # not in TUNABLE_KEYS at all


class _Cur:
    """Enough of a DB-API cursor for `_upsert`/`_read_rows`/`clear_rows`'s DELETE path."""

    def __init__(self, rows: dict[str, str]):
        self._rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        up = sql.upper()
        if "DELETE" in up:
            doomed = [k for k in params[0] if k in self._rows]
            for key in doomed:
                del self._rows[key]
        elif "INSERT" in up:
            key, value_json = params[0], params[1]
            self._rows[key] = value_json

    def fetchall(self):
        return list(self._rows.items())


class _Txn:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Conn:
    def __init__(self, rows: dict[str, str]):
        self._rows = rows

    def cursor(self):
        return _Cur(self._rows)

    def transaction(self):
        return _Txn()


class _Mirror:
    enabled = True

    def __init__(self, rows: dict[str, str]):
        self._conn = _Conn(rows)

    def connect(self):
        return True


class _Table:
    TABLE = "bot_config"

    def __init__(self, rows: dict[str, str] | None = None):
        self.rows = dict(rows or {})
        self.mirror = _Mirror(self.rows)
        self.cache_path = None


def _set(tmp_path, monkeypatch, key: str, value) -> tuple[int, object]:
    """Run the real `--set` CLI path against a temp sqlite db and a fake Postgres table,
    returning (exit_code, sqlite_connection) so the caller can inspect what actually landed.
    """
    sqlite_path = tmp_path / "tbot.sqlite3"
    conn = connect(str(sqlite_path))
    migrate(conn)

    cfg = {**dict(config_sync.DEFAULTS), "sqlite_path": str(sqlite_path)}
    monkeypatch.setattr(config_sync, "load_config", lambda *a, **kw: dict(cfg))

    table = _Table()
    code = config_sync.main(["--set", f"{key}={json.dumps(value)}"], table=table)
    return code, conn


def test_setting_a_tunable_key_bumps_that_strategys_parameter_version(tmp_path, monkeypatch):
    code, conn = _set(tmp_path, monkeypatch, TUNABLE_KEY, 25.0)

    assert code == 0, "the settings write itself must still succeed"
    version, started_at = current_parameter_version(conn, "macd_rsi")
    assert version == 2, (
        f"promoting a tunable key must bump the strategy's parameter version from 1 to 2; "
        f"got {version}")
    assert started_at is not None, (
        "the new version must carry a started_at, so the learning window actually cuts there")
    conn.close()


def test_setting_an_unrelated_key_bumps_nothing(tmp_path, monkeypatch):
    code, conn = _set(tmp_path, monkeypatch, UNRELATED_KEY, 7500.0)

    assert code == 0
    version, started_at = current_parameter_version(conn, "macd_rsi")
    assert version == 1 and started_at is None, (
        "an unrelated settings key must never bump ANY strategy's parameter version")
    conn.close()


def test_mutation_without_the_hook_the_version_never_moves(tmp_path, monkeypatch):
    """The mutation performed for real: call the bare settings-write helper this fix added the
    hook beside, skipping the hook itself, and confirm the version does NOT move -- proving the
    first test above is sensitive to exactly the defect this fix closes.
    """
    sqlite_path = tmp_path / "tbot.sqlite3"
    conn = connect(str(sqlite_path))
    migrate(conn)
    cfg = {**dict(config_sync.DEFAULTS), "sqlite_path": str(sqlite_path)}
    monkeypatch.setattr(config_sync, "load_config", lambda *a, **kw: dict(cfg))
    monkeypatch.setattr(config_sync, "_bump_versions_for_tuned_keys", lambda rows: False)

    table = _Table()
    code = config_sync.main(["--set", f"{TUNABLE_KEY}={json.dumps(25.0)}"], table=table)

    assert code == 0
    version, _ = current_parameter_version(conn, "macd_rsi")
    assert version == 1, (
        "with the hook disabled, the version must stay at 1 -- the exact pre-fix behaviour")
    conn.close()
