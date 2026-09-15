"""A changed default must reach the running bot, or say why it did not.

`ConfigTable` has the last word on every setting -- `app.py` merges its overlay
over the configuration -- and `seed` writes rows ``ON CONFLICT DO NOTHING`` so
that an operator's edit survives a redeploy. The two together mean a row seeded
from an *old* default is never revisited, so changing `config.py` changes
nothing on a service whose table was seeded before the change, and nothing
anywhere says so.

Measured on the operator's own service, 2026-09-14, from
``~/.trading-bot/config_cache.json`` (which `ConfigTable._to_cache` writes only
after a successful Postgres read): ``llm_timeout_s`` is 25 in the table and 10
in `config.py`, lowered on 2026-09-08 because two free models answered in 60s
and 167s inside a 60-second loop. The live bot has been running at 25 since,
with no warning in any log.
"""
import json
import pathlib
import tempfile

from tbot.config import DEFAULTS, env_set_keys, load_config
from tbot.storage import config_sync


# --------------------------------------------------------------- the stub
class _Rows:
    """A mirror holding `bot_config` rows, with just enough of psycopg."""

    enabled = True

    def __init__(self, rows=None, *, connects=True):
        self.rows = dict(rows or {})
        self.connects = connects
        self.deleted: list[str] = []

    def connect(self):
        return self.connects

    class _Cur:
        def __init__(self, outer):
            self.o = outer
            self.rowcount = 0

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            if "DELETE" in sql.upper():
                doomed = [k for k in params[0] if k in self.o.rows]
                for key in doomed:
                    del self.o.rows[key]
                self.o.deleted += doomed
                self.rowcount = len(doomed)

    @property
    def _conn(self):
        outer = self

        class _C:
            def cursor(self):
                return outer._Cur(outer)

        return _C()


class _Table:
    """The part of `ConfigTable` the helper touches."""

    TABLE = "bot_config"

    def __init__(self, mirror=None, cache_path=None):
        self.mirror = mirror
        self.cache_path = cache_path


# ------------------------------------------------------------- the reading
def test_a_settings_row_seeded_from_an_old_default_is_reported_not_obeyed_in_silence():
    """The whole bug in one assertion.

    `seed` is ``ON CONFLICT DO NOTHING`` on purpose, so a row written when the
    default was $5,000 outranks a default that is now $1,000 forever. Silence
    is what makes it dangerous: the operator edits `config.py`, redeploys,
    reads no error, and the bot keeps the old number.
    """
    config = {**DEFAULTS, "capital": 1000.0}
    drifted = config_sync.drift(config, {"capital": 5000.0})

    assert drifted == {"capital": (5000.0, 1000.0)}
    line = config_sync.describe(drifted)[0]
    assert "capital" in line and "5000" in line and "1000" in line


def test_a_row_that_agrees_with_the_built_in_default_is_not_reported():
    """Most rows are echoes of the default. Reporting those trains the reader
    to ignore a warning that exists to be read -- the same failure the settings
    table already had when a dead key was refused on every cycle."""
    assert config_sync.drift(DEFAULTS, dict(DEFAULTS)) == {}


def test_the_rows_the_live_service_was_running_on_are_reported_as_drift():
    """Regression against the measurement, not against a hypothetical.

    These are the values in ``~/.trading-bot/config_cache.json`` on 2026-09-14,
    which `ConfigTable` writes only from a successful Postgres read, so they
    are what `bot_config` held while the bot traded. Every one of the five
    capital settings this change moves was sitting there at its pre-$1,000
    value, and `llm_timeout_s` was at 25 against a default of 10.
    """
    live = {
        "capital": 5000.0,
        "max_concurrent_positions": 3,
        "max_cost_per_contract": 800.0,
        "daily_trading_budget": 1600.0,
        "kill_switch_daily_loss_fraction": 0.05,
        "daily_friction_budget_fraction": 0.025,
        "llm_timeout_s": 25,
        # It was an echo of an unmoved default when this test was written. The
        # $500-a-trade change parked the count at the top of its bound, so the
        # stored 30 now outranks a 500 nobody would see -- which is the whole
        # point of the report.
        "max_trades_per_day": 30,
    }
    drifted = config_sync.drift(load_config(env={}), live)

    assert set(drifted) == {
        "capital", "max_concurrent_positions", "max_cost_per_contract",
        "daily_trading_budget", "kill_switch_daily_loss_fraction",
        "daily_friction_budget_fraction", "llm_timeout_s",
        "max_trades_per_day",
    }
    # $500 now, not $1,000: `capital` became the operator's **float** -- the
    # only money that ever trades -- and every limit beside it was re-derived
    # from it. The live row is still 5,000, which is the point: the gap this
    # report exists to make visible has widened by a factor of ten.
    assert drifted["capital"] == (5000.0, 1000.0)
    assert drifted["llm_timeout_s"] == (25, 10)


def test_the_report_says_how_to_clear_the_row():
    """A warning naming a problem and not its remedy gets read once."""
    text = " ".join(config_sync.describe(
        config_sync.drift({**DEFAULTS, "capital": 1000.0}, {"capital": 5000.0})))
    assert config_sync.REMEDY in text


# ------------------------------------------------------------- the merging
def test_an_explicit_environment_override_is_not_silently_outranked_by_a_row():
    """`TBOT_CAPITAL` on this host is an instruction about this host.

    A shared table cannot know that, and `app.py` merged the table over the
    environment, so an operator who set the variable in the launchd plist got
    the table's number and no error. The row is dropped and named instead.
    """
    config = load_config(env={"TBOT_CAPITAL": "1000"})
    merged = config_sync.apply_overlay(
        config, {"capital": 5000.0, "max_trades_per_day": 12},
        env={"TBOT_CAPITAL": "1000"})

    assert merged["capital"] == 1000.0, "the environment was set deliberately"
    assert merged["max_trades_per_day"] == 12, "an unpinned row still applies"


def test_an_empty_environment_variable_does_not_count_as_an_override():
    """An unset variable in a `.env` file arrives as ``""``. `load_config`
    already ignores it, and the two rules have to agree or a row would be
    dropped in favour of nothing at all."""
    assert env_set_keys({"TBOT_CAPITAL": ""}) == frozenset()
    merged = config_sync.apply_overlay(
        load_config(env={}), {"capital": 2500.0}, env={"TBOT_CAPITAL": ""})
    assert merged["capital"] == 2500.0


def test_the_environment_rule_is_the_one_load_config_uses():
    """Two definitions of "explicitly set" would drift apart. This pins them to
    the same answer over the whole override table."""
    env = {name: "1" for name in
           (f"TBOT_{k.upper()}" for k in ("capital", "max_trades_per_day"))}
    env["TBOT_MIN_OPEN_INTEREST"] = ""
    assert env_set_keys(env) == frozenset({"capital", "max_trades_per_day"})


def test_merging_without_an_overlay_changes_nothing():
    config = load_config(env={})
    assert config_sync.apply_overlay(config, {}) == config


def test_merging_never_raises_on_a_malformed_overlay():
    """A cycle never raises, and this runs inside `build`.

    `validate_overlay` has already refused anything of the wrong type by the
    time an overlay gets here, so this is about the layer below that: whatever
    arrives, the merge reports and returns rather than stopping the start-up.
    """
    config = load_config(env={})
    merged = config_sync.apply_overlay(config, {"capital": None, "nonsense": 1})
    assert isinstance(merged, dict)
    assert merged["symbol"] == config["symbol"]


# ------------------------------------------------------------ the clearing
def test_clearing_a_row_lets_the_new_built_in_default_stand():
    """Cleared rather than rewritten: `seed` re-inserts an absent key from the
    built-in defaults at the next start, so one mechanism does the writing."""
    mirror = _Rows({"capital": 5000.0, "max_trades_per_day": 30})
    table = _Table(mirror=mirror)

    result = config_sync.clear_rows(table, ["capital"], defaults=DEFAULTS)

    assert result.rows == 1
    assert mirror.deleted == ["capital"]
    assert "max_trades_per_day" in mirror.rows, "an untouched row must survive"


def test_the_local_cache_is_cleared_too_or_an_outage_restores_the_stale_value():
    """`ConfigTable.load` falls back to the cache when Postgres is unreachable,
    by design -- reverting to built-in defaults mid-outage would move position
    sizing when the operator can least see why. A row deleted from Postgres and
    left in the cache comes back on the first outage."""
    with tempfile.TemporaryDirectory() as tmp:
        cache = pathlib.Path(tmp) / "config_cache.json"
        cache.write_text(json.dumps({"capital": 5000.0, "max_trades_per_day": 30}))
        table = _Table(mirror=_Rows({"capital": 5000.0}), cache_path=cache)

        result = config_sync.clear_rows(table, ["capital"], defaults=DEFAULTS)

        assert result.cached == 1
        assert json.loads(cache.read_text()) == {"max_trades_per_day": 30}


def test_clearing_refuses_a_key_no_default_declares():
    """Nothing reads it, so deleting it is at best a no-op and at worst a
    typo that reports success for work it did not do."""
    mirror = _Rows({"capital": 5000.0})
    result = config_sync.clear_rows(
        _Table(mirror=mirror), ["capitol"], defaults=DEFAULTS)

    assert result.rows == 0
    assert mirror.deleted == []
    assert any("capitol" in c for c in result.complaints)


def test_an_unreachable_database_is_reported_not_raised():
    """The operator runs this to fix a configuration, often because something
    is already wrong. It must say what it could not do."""
    result = config_sync.clear_rows(
        _Table(mirror=_Rows({"capital": 5000.0}, connects=False)),
        ["capital"], defaults=DEFAULTS)

    assert result.rows == 0
    assert result.complaints


def test_no_mirror_at_all_is_not_an_error():
    """Postgres is a mirror and the bot runs indefinitely without it."""
    result = config_sync.clear_rows(_Table(), ["capital"], defaults=DEFAULTS)
    assert result.rows == 0


def test_clearing_is_idempotent():
    """Restarts and retries cannot duplicate, and a second run must not report
    work it did not do."""
    mirror = _Rows({"capital": 5000.0})
    table = _Table(mirror=mirror)

    first = config_sync.clear_rows(table, ["capital"], defaults=DEFAULTS)
    second = config_sync.clear_rows(table, ["capital"], defaults=DEFAULTS)

    assert (first.rows, second.rows) == (1, 0)


# ------------------------------------------------------------------ the CLI
def test_the_command_reports_drift_and_exits_non_zero_without_apply():
    """So it can be run as a check before a deploy, and so that reading the
    configuration never changes it."""
    mirror = _Rows({"capital": 5000.0})
    table = _Table(mirror=mirror)

    code = config_sync.main([], table=table, overlay={"capital": 5000.0})

    assert code == 1
    assert mirror.deleted == [], "a report must not write"


def test_the_command_clears_the_drifted_rows_when_told_to():
    mirror = _Rows({"capital": 5000.0, "max_cost_per_contract": 800.0})
    table = _Table(mirror=mirror)

    code = config_sync.main(
        ["--apply"], table=table,
        overlay={"capital": 5000.0, "max_cost_per_contract": 800.0})

    assert code == 0
    assert sorted(mirror.deleted) == ["capital", "max_cost_per_contract"]


def test_the_command_can_be_told_exactly_which_rows_to_clear():
    mirror = _Rows({"capital": 5000.0, "max_cost_per_contract": 800.0})
    table = _Table(mirror=mirror)

    config_sync.main(["--apply", "capital"], table=table,
                     overlay={"capital": 5000.0, "max_cost_per_contract": 800.0})

    assert mirror.deleted == ["capital"]


def test_the_command_is_quiet_and_zero_when_the_table_agrees():
    table = _Table(mirror=_Rows({}))
    assert config_sync.main([], table=table, overlay={}) == 0


def test_the_helper_cannot_make_an_unread_key_look_wired_up():
    """The audit that finds unread keys reads string constants out of the AST.

    A maintenance tool that spelled out a key nothing honours would register as
    its reader, and the key would look wired up because a tool mentioned it --
    which is exactly the failure the unread ledger exists to catch. Everything
    here is driven off `DEFAULTS` instead.

    `data_dir` is the one key named, to find the settings cache beside the
    database. It is already read by `app.py` and already excluded from the
    ledger as live by derivation, so naming it here changes no verdict.
    """
    import ast

    from tbot.storage.config_table import NOT_YET_READ

    source = pathlib.Path(config_sync.__file__).read_text()
    named = {n.value for n in ast.walk(ast.parse(source))
             if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not (named & NOT_YET_READ), (
        f"{sorted(named & NOT_YET_READ)}: naming a key here would count as "
        f"reading it in the unread-key audit")
    assert named & set(DEFAULTS) <= {"data_dir"}, (
        f"{sorted(named & set(DEFAULTS) - {'data_dir'})}: drive this off "
        f"DEFAULTS rather than naming a setting")
