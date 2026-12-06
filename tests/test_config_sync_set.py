"""``config_sync --set``: a tested way to SET a settings row (STRATEGY-SPACE, group G5).

The settings table outranks a built-in default, and the only tool that touched it could CLEAR a row
(``--apply KEY``). On 2 Nov 2026 the operator asked for the news path to be turned off on paper, and
there was no tested way to write that row. ``--set KEY=VALUE`` is that way
(docs/strategy-space.md section 15, docs/config-sync-set.md). Each test is named after the mistake
it catches, and each fails when its defect is put back.

The table is a REAL SQL engine, not a recorder: in-memory SQLite behind psycopg's shape. It is in
autocommit mode like the mirror's connection, so ``transaction()`` is the only way to get one
transaction; it takes ``%s`` placeholders; and it refuses a parameter that is not text, as Postgres
does for a text column. A plain INSERT on a repeated key fails there as it fails in Postgres.

Nothing here opens the real settings table, reads the operator's ``.env`` or touches
``~/.trading-bot``: every call hands ``main`` its own table, and ``_open_table`` is replaced by a
function that fails the test. Three tests at the end of the file call the real ``_open_table`` from
a scratch working directory, with the built-in data directory moved to a scratch directory too.

The tool reads the process environment (``env_set_keys``, ``load_config``), so a ``TBOT_*`` name
that is set on the machine running the tests reaches its output. An autouse fixture blanks every
such name first; a test that needs one sets it itself.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import pathlib
import re
import sqlite3
from dataclasses import dataclass

import pytest

from tbot.config import (
    DEFAULTS,
    ENV_OVERRIDES,
    REAL_MONEY_VENUES,
    env_set_keys,
    load_config,
    real_money_venues,
    standing_rollback_rows,
)
from tbot.storage import config_sync, config_table, postgres
from tbot.storage.config_table import ConfigTable

NEWS = "news_cluster_enabled"
DEFAULT_NOTE = "set by config_sync --set"
STAMP = "2026-11-02T01:00:00.000000+00:00"

# The real function, kept before the autouse fixture below replaces it with one that fails a test.
_REAL_OPEN_TABLE = config_sync._open_table

HOST = "aws-0-us-west-2.pooler.example-db.test"
USER = "postgres.abcd1234"
PASSWORD = "S3cr3tPassw0rd"
DSN = f"postgresql://{USER}:{PASSWORD}@{HOST}:6543/postgres"
LEAKS = (DSN, HOST, USER, PASSWORD, "postgresql://")


# ------------------------------------------------------------------ the table
class _ServerGone(Exception):
    """What psycopg raises when the server goes away. Its text names the host and the user."""

    def __init__(self) -> None:
        super().__init__(f'connection to server at "{HOST}", port 6543 failed: FATAL: '
                         f'terminating connection for user "{USER}"')


class _WrongType(Exception):
    """What Postgres does with a bool or a number sent to a text column."""


@dataclass
class _Seen:
    sql: str
    params: tuple
    in_transaction: bool

    @property
    def verb(self) -> str:
        return self.sql.split(None, 1)[0].upper()


class _Cursor:
    def __init__(self, pg: _Pg) -> None:
        self.pg = pg
        self._rows: list = []
        self.rowcount = -1

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def execute(self, sql: str, params=None) -> None:
        pg = self.pg
        params = tuple(params) if params is not None else ()
        seen = _Seen(sql, params, pg.db.in_transaction)
        pg.seen.append(seen)
        for p in params:
            if p is not None and not isinstance(p, str):
                raise _WrongType(f"{type(p).__name__} sent for a text column")
        if pg.fail_when is not None:
            err = pg.fail_when(seen, pg)
            if err is not None:
                raise err
        if pg.lose_inserts and seen.verb == "INSERT":
            self._rows = []
            return
        cur = pg.db.execute(sql.replace("%s", "?"), params)
        self._rows = cur.fetchall() if cur.description else []
        self.rowcount = cur.rowcount

    def fetchall(self) -> list:
        return list(self._rows)


class _Conn:
    def __init__(self, pg: _Pg) -> None:
        self.pg = pg

    def cursor(self) -> _Cursor:
        return _Cursor(self.pg)

    @contextlib.contextmanager
    def transaction(self):
        pg = self.pg
        pg.transactions += 1
        pg.db.execute("BEGIN")
        try:
            yield self
        except BaseException:
            pg.db.execute("ROLLBACK")
            raise
        pg.db.execute("COMMIT")
        if pg.commit_reply_lost:
            # The server committed. The reply never arrived, so the client sees a failure.
            raise _ServerGone()


class _Pg:
    """A mirror holding ``bot_config`` in a real SQL engine, with just enough of psycopg."""

    enabled = True

    def __init__(self, rows=None, *, connects=True, category="general") -> None:
        self.dsn = DSN
        self.connects = connects
        self.connect_calls = 0
        self.transactions = 0
        self.seen: list[_Seen] = []
        self.fail_when = None
        self.lose_inserts = False
        self.commit_reply_lost = False
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.execute(ConfigTable.DDL)
        for key, value in (rows or {}).items():
            self.db.execute(
                "INSERT INTO bot_config (key, value_json, category, note, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (key, json.dumps(value), category, "seeded by an earlier boot", STAMP))
        self._connection = _Conn(self)

    def connect(self) -> bool:
        self.connect_calls += 1
        return self.connects

    @property
    def _conn(self) -> _Conn:
        return self._connection

    # --- what the tests look at
    def rows(self) -> dict:
        return {k: json.loads(v) for k, v in
                self.db.execute("SELECT key, value_json FROM bot_config")}

    def raw(self, key: str) -> dict:
        cur = self.db.execute(
            "SELECT key, value_json, category, note, updated_at FROM bot_config WHERE key = ?",
            (key,))
        names = [c[0] for c in cur.description]
        found = cur.fetchone()
        return dict(zip(names, found, strict=True)) if found else {}

    def count(self, key: str) -> int:
        return self.db.execute("SELECT count(*) FROM bot_config WHERE key = ?",
                               (key,)).fetchone()[0]

    @property
    def writes(self) -> list[_Seen]:
        return [s for s in self.seen if s.verb in {"INSERT", "UPDATE", "DELETE"}]

    @property
    def inserts(self) -> list[_Seen]:
        return [s for s in self.seen if s.verb == "INSERT"]


class _Table:
    """The part of ``ConfigTable`` the tool touches."""

    TABLE = "bot_config"

    def __init__(self, mirror=None, cache_path=None) -> None:
        self.mirror = mirror
        self.cache_path = cache_path


def _run(capsys, *argv, pg=None, cache=None, overlay=None):
    pg = _Pg() if pg is None else pg
    code = config_sync.main(list(argv), table=_Table(pg, cache), overlay=overlay)
    seen = capsys.readouterr()
    return code, seen.out + seen.err, pg


@pytest.fixture(autouse=True)
def _never_open_the_real_settings_table(monkeypatch):
    """A test that reached ``_open_table`` would read ``.env`` and dial the operator's Postgres."""
    def refuse():
        raise AssertionError("the test opened the real settings table")
    monkeypatch.setattr(config_sync, "_open_table", refuse)


def _blank_this_machines_settings(monkeypatch) -> None:
    """Make every ``TBOT_*`` setting name, and every real-money credential name, empty.

    Empty is absent to ``env_set_keys``, ``load_config`` and ``real_money_venues``. It is present
    and empty, not deleted, for the reason ``tests/conftest.py`` gives for its own fixtures:
    ``load_dotenv`` fills only names that are absent.
    """
    for name in ENV_OVERRIDES:
        monkeypatch.setenv(name, "")
    prefixes = tuple(prefix for venue in REAL_MONEY_VENUES.values() for prefix in venue)
    for name in [name for name in os.environ if name.startswith(prefixes)]:
        monkeypatch.setenv(name, "")


@pytest.fixture(autouse=True)
def _no_variable_from_this_machine_reaches_these_tests(monkeypatch):
    """``tests/conftest.py`` blanks the credential-shaped names and the switches that ship off, and
    leaves the rest on purpose. ``TBOT_CAPITAL`` in the shell that runs the suite therefore reached
    the tool's output, and the one test that expects only its own variable to be named failed on
    that machine and no other."""
    _blank_this_machines_settings(monkeypatch)


def test_a_variable_on_this_machine_changed_what_a_test_saw(request):
    """The fixture is applied to every test, and blanking does what it says: with a setting name
    and a credential name set, the tool sees both; after it, it sees neither."""
    assert "_no_variable_from_this_machine_reaches_these_tests" in request.fixturenames
    assert env_set_keys() == frozenset() and real_money_venues() == []
    with pytest.MonkeyPatch.context() as machine:
        machine.setenv("TBOT_CAPITAL", "7777")
        machine.setenv("HOOD_API_KEY", "not-a-real-key")
        assert env_set_keys() == {"capital"} and real_money_venues() == ["robinhood"]
        _blank_this_machines_settings(machine)
        assert env_set_keys() == frozenset() and real_money_venues() == []


# ------------------------------------------------- refused together, or not at all
# One list per kind of refusal. They are module constants because two tests read each: the test that
# names the mistake, and the test that no refusal needs the database.
OUT_OF_BOUNDS = [
    "max_position_fraction=0.9",       # over the ceiling of 0.50
    "max_position_fraction=0.0001",    # under the floor of 0.01
    "max_cost_per_contract=99999",
    "max_trades_per_day=501",
    "cycle_seconds=1",
]

NOT_JSON = [
    f"{NEWS}=False",                  # Python's spelling, not JSON's
    f"{NEWS}=yes",
    f"{NEWS}='false'",                # single quotes are not JSON
    "earnings_blackout_mode=full",    # a bare word where JSON needs quotes
    "capital=0x10",
    "capital=1_000",
    "capital=.5",
    "capital=2500usd",
    "capital=",
    "capital={",
    "capital=NaN",                    # Python's parser takes these; JSON does not have them
    "capital=Infinity",
    "capital=-Infinity",
]

CANNOT_BE_READ = [
    ("data_dir=\"/tmp/x\"", "never shared: a path"),
    ("openrouter_api_key=\"abc\"", "never shared: a credential"),
    ("dry_run=false", "never shared: a mode flag"),
    ("symbol=\"SPY\"", "never shared: identity"),
    ("news_cluster_enabld=false", "unknown: a typo"),
    ("commission_per_contract=0.65", "host only: its reader never sees the table"),
    ("chain_poll_seconds=10", "not yet read: nothing consults it"),
    ("max_trades_per_day=\"ten\"", "wrong type: text for a number"),
    (f"{NEWS}=1", "wrong type: a number for a boolean"),
    ("capital=true", "wrong type: a boolean for a number"),
    ("max_concurrent_positions=2.5", "wrong type: a fraction for a count"),
    ("earnings_blackout_mode=\"sometimes\"", "format: not a mode"),
    ("exit_trend_mode=\"ON\"", "format: wrong case"),
]

OUT_OF_ORDER = [
    ("single_leg_delta_min=0.9", "single_leg_delta_max=0.5"),
    ("spread_width_min=100", "spread_width_max=20"),
    ("opening_drive_first_entry_min=60", "opening_drive_end_min=30"),
]

NO_KEY_OR_NO_VALUE = ["capital", "=5", "capital 5", " "]

EVERY_REFUSAL_THAT_NEEDS_NO_DATABASE = [
    *([pair] for pair in OUT_OF_BOUNDS),
    *([pair] for pair in NOT_JSON),
    *([pair] for pair, _reason in CANNOT_BE_READ),
    *(list(pairs) for pairs in OUT_OF_ORDER),
    *([token] for token in NO_KEY_OR_NO_VALUE),
    ["capital=2000", "capital=3000"],       # one key named twice
]


def test_an_invalid_pair_let_the_valid_ones_be_written(capsys):
    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", "max_trades_per_day=0", "capital=2500")

    assert code != 0
    assert pg.rows() == {}, "one refused pair must stop all of them"
    assert pg.writes == [], "no statement may reach the table while any pair is refused"
    assert "max_trades_per_day" in out and "outside the safe range" in out
    assert "nothing was written" in out


@pytest.mark.parametrize("argv", EVERY_REFUSAL_THAT_NEEDS_NO_DATABASE,
                         ids=lambda argv: "+".join(map(repr, argv)))
def test_a_refusal_needed_the_database(capsys, argv):
    """Checking a value is a local act. A refusal must not dial Postgres to be told off: with
    Postgres down, "no such setting" would otherwise read as "Postgres could not be reached".
    Every kind of refusal is held to it, not only the first one that was written."""
    code, out, pg = _run(capsys, "--set", *argv)

    assert code == 1, out
    assert pg.connect_calls == 0 and pg.seen == [], f"{argv} was refused only after dialling"
    assert "could not be reached" not in out and "did not answer" not in out, out


@pytest.mark.parametrize("argv, refusals, pairs", [
    ([f"{NEWS}=false", "max_trades_per_day=0", "capital=2500"], 1, 3),
    ([f"{NEWS}=False", "max_trades_per_day=0", "capital=2500"], 2, 3),
    (["capital"], 1, 1),
    (["capital=2000", "capital=3000"], 1, 2),
])
def test_the_refusal_count_was_wrong(capsys, argv, refusals, pairs):
    """The summary line is what the operator reads last. It counts the refusals printed above it
    and the pairs typed, and a count that is off by one says that something was written or lost."""
    code, out, _pg = _run(capsys, "--set", *argv)

    assert code == 1
    assert out.count("  ! ") == refusals, out
    assert f"nothing was written: {refusals} refusal(s) in {pairs} pair(s)." in out, out


@pytest.mark.parametrize("pair", OUT_OF_BOUNDS)
def test_a_value_outside_its_bounds_was_clamped_instead_of_refused(capsys, pair):
    key = pair.split("=")[0]
    code, out, pg = _run(capsys, "--set", pair)

    assert code != 0
    assert key not in pg.rows(), f"{pair} was written, perhaps clamped"
    assert pg.writes == []
    assert "outside the safe range" in out and "refused rather than clamped" in out


@pytest.mark.parametrize("pair", NOT_JSON)
def test_a_value_that_was_not_json_was_guessed_at(capsys, pair):
    key = pair.split("=")[0]
    code, out, pg = _run(capsys, "--set", pair)

    assert code != 0
    assert key not in pg.rows(), f"{pair} was read as some value and written"
    assert pg.writes == []
    assert "not valid JSON" in out


@pytest.mark.parametrize("pair, hint", [
    ("earnings_blackout_mode=full", "earnings_blackout_mode='\"full\"'"),
    (f"{NEWS}=False", "true or false, in lower case"),
    ("capital=2500usd", "written plainly"),
    ("no_such_setting=x", None),
])
def test_a_value_that_was_not_json_was_not_explained(capsys, pair, hint):
    """The refusal is the rule; the hint is how the operator gets unstuck at one in the morning."""
    code, out, pg = _run(capsys, "--set", pair)

    assert code != 0 and pg.rows() == {}
    if hint is not None:
        assert hint in out


@pytest.mark.parametrize("pair, reason", CANNOT_BE_READ)
def test_a_row_the_reader_cannot_use_was_written(capsys, pair, reason):
    key = pair.split("=")[0]
    code, out, pg = _run(capsys, "--set", pair)

    assert code != 0, reason
    assert key not in pg.rows(), reason
    assert pg.writes == [], reason
    assert key in out, f"the refusal did not name the key ({reason})"


@pytest.mark.parametrize("pairs", OUT_OF_ORDER)
def test_an_ordering_between_two_new_rows_was_written(capsys, pairs):
    code, out, pg = _run(capsys, "--set", *pairs)

    assert code != 0
    assert pg.rows() == {} and pg.writes == []
    assert "refused because" in out


def test_an_ordering_broken_against_a_standing_row_was_written(capsys):
    """The loader judges the whole table. A row that is fine beside the DEFAULT of its partner
    can still break the order with a row already standing, and the bot would then refuse it at
    boot, quietly, while the operator believes it is set."""
    standing = {"opening_drive_end_min": 20.0, "no_such_setting_left_by_an_old_build": 1}
    pg = _Pg(standing)

    code, out, pg = _run(capsys, "--set", "opening_drive_first_entry_min=25", pg=pg)

    assert code != 0
    assert pg.rows() == standing, "the row was written beside a partner it breaks the order with"
    assert pg.writes == []
    assert "opening_drive_first_entry_min" in out and "opening_drive_end_min" in out

    # The same row beside a partner that keeps the order is fine, and a stale row nobody reads
    # does not stop it: only the keys being set are judged.
    code, out, pg = _run(capsys, "--set", "opening_drive_first_entry_min=10", pg=pg)
    assert code == 0, out
    assert pg.rows()["opening_drive_first_entry_min"] == 10.0

    # Both halves in one command are judged together, so the pair repairs the order.
    code, out, pg = _run(capsys, "--set", "opening_drive_first_entry_min=25",
                         "opening_drive_end_min=200", pg=pg)
    assert code == 0, out
    assert pg.rows()["opening_drive_end_min"] == 200.0


def test_a_key_named_twice_was_resolved_by_guessing(capsys):
    code, out, pg = _run(capsys, "--set", "capital=2000", "capital=3000")
    assert code != 0 and pg.rows() == {} and pg.writes == []
    assert "capital" in out and "more than once" in out

    code, out, pg = _run(capsys, "--set", "capital=2000", "capital=2000")
    assert code != 0 and pg.rows() == {} and pg.writes == []


@pytest.mark.parametrize("token", NO_KEY_OR_NO_VALUE)
def test_a_pair_without_a_key_and_a_value_was_accepted(capsys, token):
    code, out, pg = _run(capsys, "--set", token)

    assert code != 0
    assert pg.rows() == {} and pg.writes == []
    assert "KEY=VALUE" in out


def test_infinity_was_stored_for_a_setting_with_no_bound(capsys, monkeypatch):
    """Every number the system reads today has a bound, which is why this needs one removed. A
    key that gains no bound would take ``1e999`` (valid JSON, and infinity once parsed) and a
    ``10 ** 400`` that cannot become a float, and ``json.dumps`` would store the first as
    ``Infinity``."""
    monkeypatch.delitem(config_table.BOUNDS, "capital")

    for text in ("1e999", "1" + "0" * 400):
        code, out, pg = _run(capsys, "--set", f"capital={text}")
        assert code != 0, text
        assert pg.rows() == {} and pg.writes == [], text
        assert "capital" in out


def test_a_second_set_flag_replaced_the_first(capsys):
    """argparse keeps only the last of a repeated option unless told to extend it, so
    ``--set a=1 --set b=2`` would have written b and said nothing about a."""
    code, out, pg = _run(capsys, "--set", "capital=2500", "--set", f"{NEWS}=false")

    assert code == 0, out
    assert pg.rows() == {"capital": 2500.0, NEWS: False}


# ----------------------------------------------------- the two ways to say "no write"
def test_a_dry_run_wrote(capsys, tmp_path):
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({"capital": 5000.0}))
    pg = _Pg({"capital": 5000.0})

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", "capital=2500", "--dry-run",
                         pg=pg, cache=cache)

    assert code == 0, out
    assert pg.rows() == {"capital": 5000.0}
    assert pg.writes == [] and pg.transactions == 0
    assert json.loads(cache.read_text()) == {"capital": 5000.0}, "a dry run rewrote the cache"
    assert "dry run" in out and "nothing was written" in out
    assert re.search(r"capital: 5000\.0 \(settings row\) -> 2500\.0", out), "no plan was printed"
    assert "takes effect" not in out, "a dry run said the value was set"


def test_a_dry_run_that_found_a_refusal_exited_clean(capsys):
    code, out, _pg = _run(capsys, "--set", "max_trades_per_day=0", "--dry-run")
    assert code != 0 and "outside the safe range" in out


@pytest.mark.parametrize("argv", [
    ["--set", f"{NEWS}=false", "--apply"],
    ["--apply", "--set", f"{NEWS}=false"],
    ["--set", f"{NEWS}=false", "--apply", "capital"],
    ["capital", "--set", f"{NEWS}=false"],
])
def test_set_and_apply_ran_together(capsys, argv):
    pg = _Pg({"capital": 5000.0})

    code, out, pg = _run(capsys, *argv, pg=pg, overlay={"capital": 5000.0})

    assert code == 2, "misuse is exit 2, which docs/config-sync-set.md promises; 1 is a refusal"
    assert pg.connect_calls == 0 and pg.seen == [], "the table was touched before the refusal"
    assert pg.rows() == {"capital": 5000.0}, "a row was deleted or written"
    assert "nothing was written" in out


@pytest.mark.parametrize("argv", [
    ["--apply", "--dry-run"],
    ["--apply", "capital", "--dry-run"],
    ["--dry-run"],
    ["--note", "why"],
    ["--apply", "--note", "why"],
])
def test_a_dry_run_beside_apply_deleted_rows(capsys, argv):
    """``--apply --dry-run`` reads as "show me what would be cleared" and, if the second flag
    were ignored, would clear it."""
    pg = _Pg({"capital": 5000.0})

    code, out, pg = _run(capsys, *argv, pg=pg, overlay={"capital": 5000.0})

    assert code == 2, "misuse is exit 2, which docs/config-sync-set.md promises; 1 is a refusal"
    assert pg.rows() == {"capital": 5000.0}, "a flag meant for --set was ignored and rows went"
    assert pg.connect_calls == 0 and pg.seen == []
    assert "--set" in out


# ----------------------------------------------------------- Postgres is not there
@pytest.mark.parametrize("dry", [False, True])
def test_an_unreachable_database_looked_like_success(capsys, dry):
    pg = _Pg(connects=False)

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", *(["--dry-run"] if dry else []), pg=pg)

    assert code != 0
    assert pg.connect_calls == 1 and pg.seen == []
    assert "Postgres" in out and "nothing was written" in out
    assert "takes effect" not in out


def test_no_settings_table_looked_like_success(capsys):
    code = config_sync.main(["--set", f"{NEWS}=false"], table=_Table(None))
    out = capsys.readouterr().out

    assert code != 0
    assert "nothing was written" in out and "no settings table" in out


def test_a_host_with_no_database_address_looked_like_an_outage(capsys):
    """Not configured and not answering are different facts and the operator acts on them
    differently: one wants a line in ``.env``, the other wants patience."""
    pg = _Pg(connects=False)
    pg.enabled = False

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", pg=pg)

    assert code != 0 and pg.seen == []
    assert "not configured" in out
    assert "did not answer" not in out


def test_a_read_that_failed_looked_like_an_empty_table(capsys):
    """A table that cannot be read has no old values to show. Treating that as "no rows" would
    write blind and print a false "old" for every key."""
    pg = _Pg({"capital": 5000.0})
    pg.fail_when = lambda s, _pg: _ServerGone() if s.verb == "SELECT" else None

    code, out, pg = _run(capsys, "--set", "capital=2500", pg=pg)

    assert code != 0
    assert pg.rows() == {"capital": 5000.0} and pg.writes == []
    assert "could not read" in out and "nothing was written" in out


# ------------------------------------------------------------- what it writes
def test_a_repeated_set_duplicated_a_row(capsys):
    pg = _Pg()

    code, out, _ = _run(capsys, "--set", f"{NEWS}=false", pg=pg)
    assert code == 0, out
    assert pg.rows() == {NEWS: False}

    code, out, _ = _run(capsys, "--set", f"{NEWS}=true", pg=pg)
    assert code == 0, out
    assert pg.rows() == {NEWS: True}, "a second --set did not change the value"

    code, out, _ = _run(capsys, "--set", f"{NEWS}=true", pg=pg)
    assert code == 0, out
    assert pg.count(NEWS) == 1 and len(pg.rows()) == 1, "a repeat made a second row"
    assert "wrote 1 settings row(s) in one transaction and read them back." in out, out


def test_the_old_value_was_not_shown(capsys):
    pg = _Pg({"capital": 5000.0})

    code, out, pg = _run(capsys, "--set", "capital=2500", f"{NEWS}=false", pg=pg)

    assert code == 0, out
    assert re.search(r"capital: 5000\.0 \(settings row\) -> 2500\.0", out), out
    assert re.search(rf"{NEWS}: true \(built-in default, no row\) -> false", out), out
    assert "no change in value" not in out, "a row that changes was called unchanged"
    assert "takes effect at the next start" in out
    assert "wrote 2 settings row(s) in one transaction and read them back." in out, out
    assert pg.rows() == {"capital": 2500.0, NEWS: False}


def test_an_unchanged_row_was_called_a_change(capsys):
    """After a failed write the operator runs the same command with ``--dry-run``. A row that is
    already there with this value, and this type, is the answer, and it has to be said."""
    pg = _Pg({"capital": 5000.0})

    code, out, _ = _run(capsys, "--set", "capital=5000", f"{NEWS}=true", "--dry-run", pg=pg)

    assert code == 0, out
    assert "capital: 5000.0 (settings row) -> 5000.0 (no change in value)" in out, out
    assert f"{NEWS}: true (built-in default, no row) -> true (no change in value)" in out, out


def test_a_whole_number_row_replaced_by_the_float_was_called_unchanged(capsys):
    """``0 == 0.0``, and the row is still not the same row: the integer 0 is not the rollback the
    next bare ``--apply`` keeps, and the float is. Saying "no change" would hide the one thing this
    write fixes."""
    pg = _Pg({"quick_profit_fraction": 0})

    code, out, pg = _run(capsys, "--set", "quick_profit_fraction=0", pg=pg)

    assert code == 0, out
    assert "quick_profit_fraction: 0 (settings row) -> 0.0\n" in out, out
    assert "no change in value" not in out, out
    assert pg.raw("quick_profit_fraction")["value_json"] == "0.0"


def test_an_unreadable_row_was_called_unchanged(capsys):
    """The old value of an unreadable row is not known. Its replacement equals the built-in
    default here, so a comparison that forgot the row is unreadable would say "no change"."""
    pg = _Pg()
    pg.db.execute("INSERT INTO bot_config (key, value_json, updated_at) VALUES (?, ?, ?)",
                  ("capital", "{not json", STAMP))

    code, out, pg = _run(capsys, "--set", "capital=1000", pg=pg)

    assert code == 0, out
    assert "capital: unreadable row ('{not json') -> 1000.0\n" in out, out
    assert "no change in value" not in out, out
    assert pg.rows() == {"capital": 1000.0}


def test_an_unreadable_row_stopped_the_fix(capsys):
    """The tool is run to repair a configuration, often because something is already wrong."""
    pg = _Pg()
    pg.db.execute("INSERT INTO bot_config (key, value_json, updated_at) VALUES (?, ?, ?)",
                  ("capital", "{not json", STAMP))

    code, out, pg = _run(capsys, "--set", "capital=2500", pg=pg)

    assert code == 0, out
    assert pg.rows() == {"capital": 2500.0}
    assert "unreadable" in out


def test_a_whole_number_for_a_float_setting_lost_the_rollback(capsys):
    """``standing_rollback_rows`` keeps the Friday-mode way back from a bare ``--apply`` only when
    the row has the rollback's own TYPE (``type(row) is type(value)``). ``--set
    quick_profit_fraction=0`` parsed as the integer 0 and stored ``0``; the next bare ``--apply``
    then deleted the rollback it had just written, and the next boot re-seeded 0.04."""
    code, out, pg = _run(capsys, "--set", "quick_profit_fraction=0", "max_cost_per_contract=250",
                         "daily_trading_budget=900", "max_dte=45.0", "chain_warm_max_dte=60")

    assert code == 0, out
    stored = {k: pg.raw(k)["value_json"] for k in pg.rows()}
    assert stored["quick_profit_fraction"] == "0.0"
    assert stored["max_cost_per_contract"] == "250.0"
    assert stored["daily_trading_budget"] == "900.0"
    assert stored["max_dte"] == "45", "a whole float for a count becomes the count"
    kept = standing_rollback_rows(load_config(env={}), pg.rows())
    assert {"quick_profit_fraction", "max_cost_per_contract", "daily_trading_budget",
            "max_dte", "chain_warm_max_dte"} <= kept


def test_a_row_was_stamped_without_a_timezone(capsys):
    code, out, pg = _run(capsys, "--set", f"{NEWS}=false")

    assert code == 0, out
    stamp = dt.datetime.fromisoformat(pg.raw(NEWS)["updated_at"])
    assert stamp.tzinfo is not None, "a naive stamp is an error, not a default to UTC"
    assert stamp.utcoffset() == dt.timedelta(0)
    assert abs(dt.datetime.now(dt.UTC) - stamp) < dt.timedelta(minutes=5)


def test_the_stamp_was_not_the_one_every_other_writer_uses(capsys, monkeypatch):
    monkeypatch.setattr(config_sync, "utcnow_iso", lambda: "2026-11-03T07:30:00.000000+00:00")

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false")

    assert code == 0, out
    assert pg.raw(NEWS)["updated_at"] == "2026-11-03T07:30:00.000000+00:00"


def test_the_note_was_dropped_or_the_category_was_reset(capsys):
    pg = _Pg({NEWS: True}, category="risk")

    _run(capsys, "--set", f"{NEWS}=false", pg=pg)
    assert pg.raw(NEWS)["note"] == DEFAULT_NOTE
    assert pg.raw(NEWS)["category"] == "risk", "an update replaced the row instead of updating it"

    _run(capsys, "--set", f"{NEWS}=false", "--note", "chart only while the news path is off",
         pg=pg)
    assert pg.raw(NEWS)["note"] == "chart only while the news path is off"

    _run(capsys, "--set", "capital=2500", pg=pg)
    assert pg.raw("capital")["category"] == "general"


def test_every_row_was_written_outside_one_transaction(capsys):
    code, out, pg = _run(capsys, "--set", "capital=2500", "max_trades_per_day=4", f"{NEWS}=false")

    assert code == 0, out
    assert len(pg.inserts) >= 1
    assert all(s.in_transaction for s in pg.inserts), "a row was written outside the transaction"
    assert pg.transactions == 1, "the rows were written in more than one transaction"


def test_a_half_written_batch_survived_a_failed_write(capsys):
    before = {"capital": 5000.0, "max_trades_per_day": 3}
    pg = _Pg(before)
    pg.fail_when = lambda s, _pg: (_ServerGone() if s.verb == "INSERT" and NEWS in s.params
                                   else None)

    code, out, pg = _run(capsys, "--set", "capital=2500", "max_trades_per_day=4", f"{NEWS}=false",
                         pg=pg)

    assert code != 0
    assert pg.rows() == before, "the rows before the failed one stayed written"
    assert "takes effect" not in out
    assert "did not complete" in out


def test_a_commit_whose_reply_was_lost_was_called_a_write_that_kept_nothing(capsys, tmp_path):
    """The server can commit and the reply can be lost. The client sees a failure and the rows are
    written. "No part of it was kept" was then false, and the operator who believed it would run a
    different command next."""
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({"capital": 5000.0}))
    pg = _Pg()
    pg.commit_reply_lost = True

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", "capital=2500", pg=pg, cache=cache)

    assert code == 1, out
    assert pg.rows() == {NEWS: False, "capital": 2500.0}, "the double did not lose a reply"
    assert "did not complete" in out and "_ServerGone" in out
    assert "no part of it was kept" not in out, out
    assert "may have kept all of them" in out and "cannot tell which" in out, out
    assert "--dry-run" in out and "A repeat is safe" in out, out
    assert "takes effect" not in out
    for secret in LEAKS:
        assert secret not in out
    assert json.loads(cache.read_text()) == {"capital": 5000.0}, "a failed run updated the cache"

    # What the message says to do works. The plan now shows each row as already written, and the
    # same command run again changes nothing but the stamp, and updates the local cache.
    pg.commit_reply_lost = False
    code, out, _ = _run(capsys, "--set", f"{NEWS}=false", "capital=2500", "--dry-run", pg=pg,
                        cache=cache)
    assert code == 0 and out.count("(no change in value)") == 2, out
    assert json.loads(cache.read_text()) == {"capital": 5000.0}, "a dry run updated the cache"
    code, out, _ = _run(capsys, "--set", f"{NEWS}=false", "capital=2500", pg=pg, cache=cache)
    assert code == 0 and pg.count(NEWS) == 1 and pg.count("capital") == 1, out
    assert json.loads(cache.read_text()) == {"capital": 2500.0, NEWS: False}, (
        "the repeat left the cache as it was")


def test_a_write_that_did_not_land_was_reported_as_done(capsys):
    pg = _Pg()
    pg.lose_inserts = True

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", pg=pg)

    assert code != 0
    assert "does not hold" in out and NEWS in out
    assert "takes effect" not in out


def test_a_table_that_would_not_open_escaped_the_tool(capsys, monkeypatch):
    """Opening the table loads ``.env`` and builds the mirror. Whatever that raises is named by its
    class, never by its text, which can hold the address."""
    def open_table():
        raise _ServerGone()

    monkeypatch.setattr(config_sync, "_open_table", open_table)

    code = config_sync.main(["--set", f"{NEWS}=false"])
    out = capsys.readouterr().out

    assert code != 0 and "could not open the settings table" in out and "_ServerGone" in out
    for secret in LEAKS:
        assert secret not in out


def test_set_without_a_table_never_opened_one(capsys, monkeypatch):
    pg = _Pg()
    opened = []

    def open_table():
        opened.append("opened")
        return _Table(pg)

    monkeypatch.setattr(config_sync, "_open_table", open_table)

    code = config_sync.main(["--set", f"{NEWS}=false"])
    out = capsys.readouterr().out

    assert code == 0, out
    assert opened == ["opened"]
    assert pg.rows() == {NEWS: False}


# ------------------------------------------------------------ the local cache
def test_the_local_cache_kept_the_old_value(capsys, tmp_path):
    """``ConfigTable.load`` falls back to this file when Postgres is down at the next start. A
    row set in Postgres and left out of it is the old value, back, on the first outage."""
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({"capital": 5000.0, "max_trades_per_day": 3}))
    pg = _Pg({"capital": 5000.0, "max_trades_per_day": 3})

    code, out, pg = _run(capsys, "--set", "capital=2500", f"{NEWS}=false", pg=pg, cache=cache)

    assert code == 0, out
    assert json.loads(cache.read_text()) == {"capital": 2500.0, "max_trades_per_day": 3,
                                             NEWS: False}
    assert "updated 2 key(s) in the local settings cache." in out, out
    assert not list(tmp_path.glob("*.tmp")), "the temporary file was left beside the cache"


def test_a_missing_cache_was_created_from_nothing(capsys, tmp_path):
    """No cache means this host never loaded the table. A cache holding only the new row would
    pass for the whole table during an outage."""
    cache = tmp_path / "config_cache.json"

    code, out, _ = _run(capsys, "--set", f"{NEWS}=false", cache=cache)

    assert code == 0, out
    assert not cache.exists()
    assert "local settings cache" not in out, "a cache that was never there was reported"


def test_the_cache_was_rewritten_in_place(capsys, tmp_path, monkeypatch):
    """A write cut part-way leaves half a file. The cache is what the bot starts from when Postgres
    is down, so it is written beside itself and moved over the old one, as ``ConfigTable`` does."""
    cache = tmp_path / "config_cache.json"
    original = {"capital": 5000.0}
    cache.write_text(json.dumps(original))
    pg = _Pg({"capital": 5000.0})
    real = pathlib.Path.write_text

    def cut_off(self, data, *args, **kwargs):
        real(self, data[: len(data) // 2], *args, **kwargs)
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(pathlib.Path, "write_text", cut_off)
        code, out, pg = _run(capsys, "--set", "capital=2500", pg=pg, cache=cache)

    assert pg.rows() == {"capital": 2500.0}, "the table is the truth and was written"
    assert code == 1, out
    assert json.loads(cache.read_text()) == original, "the cache was left half written"
    assert "could not rewrite the local settings cache (OSError)" in out, out
    assert "No space left" not in out, "the text of an error was printed, not its class"


@pytest.mark.parametrize("content, said", [
    ("{not json", "could not read the local settings cache (JSONDecodeError)"),
    ("[1, 2]", "the local settings cache does not hold an object"),
])
def test_an_unreadable_cache_looked_like_success(capsys, tmp_path, content, said):
    cache = tmp_path / "config_cache.json"
    cache.write_text(content)

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", cache=cache)

    assert pg.rows() == {NEWS: False}, "the table is the truth and was written"
    assert code != 0, "the stale cache would restore the old value in an outage"
    assert said in out, out
    assert "Expecting" not in out, "the decoder's own text was printed, not the class"


def test_a_cache_that_could_not_be_opened_printed_where_it_is(capsys, tmp_path, monkeypatch):
    """Only the class of an error is printed. The text of an operating-system error holds a path."""
    cache = tmp_path / "config_cache.json"
    cache.write_text("{}")
    real = pathlib.Path.read_text

    def refuse(self, *args, **kwargs):
        if self == cache:
            raise PermissionError(13, "Permission denied", str(cache))
        return real(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(pathlib.Path, "read_text", refuse)
        code, out, pg = _run(capsys, "--set", f"{NEWS}=false", cache=cache)

    assert pg.rows() == {NEWS: False} and code == 1, out
    assert "could not read the local settings cache (PermissionError)" in out, out
    assert str(tmp_path) not in out and "Permission denied" not in out, out


def test_a_failed_read_back_looked_like_a_verified_write(capsys):
    pg = _Pg()
    pg.fail_when = lambda s, p: _ServerGone() if s.verb == "SELECT" and p.inserts else None

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", pg=pg)

    assert code != 0
    assert "could not be read back" in out and "takes effect" not in out
    for secret in LEAKS:
        assert secret not in out


def test_a_connect_that_raised_escaped_the_tool(capsys):
    pg = _Pg()

    def connect():
        raise _ServerGone()

    pg.connect = connect

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", pg=pg)

    assert code != 0 and pg.seen == []
    assert "could not be reached" in out and "_ServerGone" in out
    for secret in LEAKS:
        assert secret not in out


def test_a_refusal_the_second_look_could_not_name_was_accepted(capsys, monkeypatch):
    """The second look judges the whole table. If it loses a key and says nothing about it,
    the key is still refused: never silently accepted."""
    real = config_sync.validate_overlay
    calls = []

    def second_look_loses_the_key(overlay, defaults):
        calls.append(overlay)
        accepted, complaints = real(overlay, defaults)
        if len(calls) == 2:
            return {}, []
        return accepted, complaints

    monkeypatch.setattr(config_sync, "validate_overlay", second_look_loses_the_key)

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false")

    assert len(calls) == 2, "the table was not judged a second time"
    assert code != 0 and pg.rows() == {} and pg.writes == []
    assert NEWS in out and "already in the table" in out


# ---------------------------------------------------------- the profile, the host
@pytest.mark.parametrize("pair", [
    f"{NEWS}=false",                                   # PROD_PINNED: a switch held at its old value
    "max_cost_per_contract=400",                       # PROD_CEILINGS: clamped down
    "target_friction_multiple=4",                      # PROD_FLOORS: raised up
    "long_term_enabled=true",                          # LONG_TERM_PINNED
    "earnings_blackout_mode=\"same_day\"",             # R17_PINNED
    "drive_refire_min_gap_min=5",                      # DRIVE_PROD_FLOORS
])
def test_a_prod_pin_was_not_mentioned(capsys, pair):
    key = pair.split("=")[0]
    code, out, pg = _run(capsys, "--set", pair)

    assert code == 0, out
    assert key in pg.rows(), "a pin on prod must not stop the row on paper"
    assert "The pin wins on a prod profile" in out, out


@pytest.mark.parametrize("pair", [
    f"{NEWS}=true",                  # the pin and the row agree
    "max_cost_per_contract=200",     # under the prod ceiling
    "target_friction_multiple=12",    # over the prod floor
    "long_term_enabled=false",
    "held_watch_max_requests_per_60s=12",   # under the prod ceiling of a different dict
])
def test_a_row_the_prod_pin_agrees_with_was_called_overridden(capsys, pair):
    """A key prod holds to something is named even when the row sits inside the limit; it is only
    said to LOSE when prod would run another value."""
    code, out, _pg = _run(capsys, "--set", pair)

    assert code == 0, out
    assert "pin wins" not in out, f"a pin that changes nothing was reported as winning: {out}"
    assert "a prod profile limits this key" in out, f"the pinned key was not named: {out}"
    assert "prod runs" in out and "as written" in out


def test_a_key_prod_does_not_hold_was_called_pinned(capsys):
    code, out, _pg = _run(capsys, "--set", "capital=2500", "min_premium=0.5")

    assert code == 0, out
    assert "a prod profile" not in out, out


def test_the_prod_check_was_noisy_or_named_the_wrong_value(capsys, caplog):
    """The check runs ``enforce_profile`` for a prod host. That function logs at WARNING for each
    value it moves, in words about a running prod bot; none of that may reach the operator."""
    with caplog.at_level("DEBUG"):
        code, out, _ = _run(capsys, "--set", "max_cost_per_contract=400")

    assert code == 0, out
    assert "250" in out, "the value prod runs was not named"
    assert not [r for r in caplog.records if r.name == "tbot.config"], caplog.text
    assert "using 250" not in out and "prod:" not in out


def test_a_prod_check_that_failed_stopped_the_write(capsys, monkeypatch):
    """The prod notes are a courtesy. A stage never raises: the row is still written."""
    def broken(cfg, env=None):
        raise RuntimeError("enforce_profile is broken")

    monkeypatch.setattr(config_sync, "enforce_profile", broken)

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false")

    assert code == 0, out
    assert pg.rows() == {NEWS: False}
    assert "could not work out which of these a prod profile pins" in out


@pytest.mark.parametrize("pair, said", [
    # differs from the built-in value, no rollback, not acknowledged. (`news_cluster_enabled` false
    # was this example until S-C11, 20 Nov 2026, acknowledged it as a deliberate row: a bare
    # `--apply` keeps it, so it is the example of the opposite case further down.)
    ("max_trades_per_day=7", True),
    ("capital=2500", True),
    (f"{NEWS}=true", False),                  # the same as the built-in value: not drift
    ("quick_profit_fraction=0", False),       # a documented rollback row: kept by a bare --apply
    (f"{NEWS}=false", False),                 # an acknowledged deliberate row (S-C11): kept too
    ("max_cost_per_contract=250", False),
])
def test_a_bare_apply_deleted_the_row_just_set_and_nothing_said_so(capsys, pair, said):
    """``--apply`` with no names clears every row that differs from the built-in value except the
    documented rollbacks. The operator sets a row, the deploy runs a bare ``--apply``, and the row
    is gone without a word. The row is not lost to the tool: it was told at the time."""
    code, out, _pg = _run(capsys, "--set", pair)

    assert code == 0, out
    assert ("bare --apply deletes the row for" in out) is said, out
    if said:
        assert pair.split("=")[0] in out.split("bare --apply deletes the row for")[1]


ROLLBACK_BEHIND_A_SWITCH = [
    ({"quick_profit_enabled": False}, "target_friction_multiple=10"),
    ({"quick_profit_enabled": False}, "max_hold_hours=2"),
    ({"giveback_enabled": False}, "stop_fraction=0.5"),
]


@pytest.mark.parametrize("standing, pair", ROLLBACK_BEHIND_A_SWITCH)
def test_a_bare_apply_note_forgot_the_rollback_switch_already_in_the_table(capsys, standing, pair):
    """A rollback row is kept by a bare ``--apply`` while its master switch is off, by a row or by
    the environment. The note judged the new row alone, against the built-in switch, which is on,
    and said a row would be deleted that the real loader keeps."""
    key = pair.split("=")[0]

    code, out, pg = _run(capsys, "--set", pair, pg=_Pg(standing))

    assert code == 0, out
    assert key in standing_rollback_rows(load_config(env={}), pg.rows()), "not a kept row after all"
    assert "bare --apply deletes the row" not in out, out

    # The same row with no switch row beside it is NOT kept, and is still said to be deleted.
    code, out, _ = _run(capsys, "--set", pair)
    assert code == 0 and f"bare --apply deletes the row for {key}" in out, out


@pytest.mark.parametrize("standing, pair", ROLLBACK_BEHIND_A_SWITCH)
def test_a_bare_apply_note_forgot_the_rollback_switch_the_environment_holds(
        capsys, monkeypatch, standing, pair):
    switch = next(iter(standing))
    monkeypatch.setenv(f"TBOT_{switch.upper()}", "false")

    code, out, _pg = _run(capsys, "--set", pair)

    assert code == 0, out
    assert "bare --apply deletes the row" not in out, out


def test_a_row_the_environment_outranks_was_set_without_a_word(capsys, monkeypatch):
    """``apply_overlay`` drops a row for a key the host's environment sets, and logs it. The
    operator ran ``--set`` to change behaviour; if this shell can see the variable that makes the
    row inert, say so now rather than at the next boot."""
    monkeypatch.setenv("TBOT_NEWS_CLUSTER_ENABLED", "true")

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", "capital=2500")

    assert code == 0, out
    assert pg.rows() == {NEWS: False, "capital": 2500.0}
    assert "TBOT_NEWS_CLUSTER_ENABLED" in out
    assert "TBOT_CAPITAL" not in out, "a variable that is not set was named"


def test_an_ordering_the_environment_breaks_was_written_without_a_word(capsys, monkeypatch):
    """The second look judges against the built-in defaults, as the design says. The loader judges
    against the defaults with the HOST's environment applied, and a key the environment sets keeps
    its variable. A first entry of 50 minutes is fine beside the built-in end of 360 and is refused
    beside ``TBOT_OPENING_DRIVE_END_MIN=40``, in the log, at the next start. This shell is not
    necessarily the host, so the answer is a note and not a refusal."""
    monkeypatch.setenv("TBOT_OPENING_DRIVE_END_MIN", "40")

    code, out, pg = _run(capsys, "--set", "opening_drive_first_entry_min=50")

    assert code == 0, out
    assert pg.rows() == {"opening_drive_first_entry_min": 50.0}, "a note is not a refusal"
    assert "this environment sets TBOT_OPENING_DRIVE_END_MIN" in out, out
    assert "refuses the row at the next start" in out, out
    assert "opening_drive_first_entry_min=50.0 leaves opening_drive_end_min=40.0" in out, out

    # The note is true: the loader, given this table and this environment, does not run the row.
    merged = config_sync.apply_overlay(load_config(), pg.rows())
    assert merged["opening_drive_first_entry_min"] == DEFAULTS["opening_drive_first_entry_min"]


def test_an_ordering_broken_by_a_pinned_half_of_the_same_command_was_written_without_a_word(
        capsys, monkeypatch):
    monkeypatch.setenv("TBOT_OPENING_DRIVE_END_MIN", "40")

    code, out, pg = _run(capsys, "--set", "opening_drive_first_entry_min=50",
                         "opening_drive_end_min=200")

    assert code == 0, out
    assert "A host that sets it uses the variable and ignores this row." in out, out
    assert "refuses the row at the next start" in out, out
    assert "opening_drive_first_entry_min=50.0 leaves opening_drive_end_min=40.0" in out, out
    merged = config_sync.apply_overlay(load_config(), pg.rows())
    assert merged["opening_drive_first_entry_min"] == DEFAULTS["opening_drive_first_entry_min"]


@pytest.mark.parametrize("variable, value", [
    ("TBOT_PROFILE", "prod"),
    ("HOOD_API_KEY", "not-a-real-key"),   # a real-money venue's credentials make the profile prod
])
def test_an_ordering_a_prod_profile_breaks_was_written_without_a_word(
        capsys, monkeypatch, variable, value):
    """A prod profile caps the end of the opening drive at 28 minutes. A first entry of 30 is fine
    beside the built-in end of 360 and is refused on a prod host. No variable is set for the
    partner, so the note cannot name one. The profile is prod by its own variable or by the
    credentials of a real-money venue, and the second way sets no ``TBOT_*`` name at all."""
    monkeypatch.setenv(variable, value)

    code, out, pg = _run(capsys, "--set", "opening_drive_first_entry_min=30")

    assert code == 0, out
    assert pg.rows() == {"opening_drive_first_entry_min": 30.0}, "a note is not a refusal"
    assert "changes a value that this row is ordered against" in out, out
    assert "refuses the row at the next start" in out, out
    assert "opening_drive_first_entry_min=30.0 leaves opening_drive_end_min=28.0" in out, out
    # The note is true: the loader, given this table on a prod host, does not run the row.
    merged = config_sync.apply_overlay(load_config(), pg.rows())
    assert merged["opening_drive_first_entry_min"] == DEFAULTS["opening_drive_first_entry_min"]


@pytest.mark.parametrize("variable, value", [
    ("TBOT_OPENING_DRIVE_END_MIN", "200"),               # the partner's variable keeps the order
    ("TBOT_CAPITAL", "7777"),                            # a variable for a key outside the order
    ("TBOT_OPENING_DRIVE_FIRST_ENTRY_MIN", "5"),         # the row's own key: the row is dropped
])
def test_an_ordering_the_environment_keeps_was_called_broken(capsys, monkeypatch, variable, value):
    monkeypatch.setenv(variable, value)

    code, out, _pg = _run(capsys, "--set", "opening_drive_first_entry_min=50")

    assert code == 0, out
    assert "refuses the row at the next start" not in out, out


def test_a_configuration_that_would_not_load_stopped_the_write(capsys, monkeypatch):
    """The notes read the configuration this shell would run with. They are a courtesy: when it
    cannot be read the rows are still written, and the notes fall back to the built-in values."""
    def broken(env=None):
        raise RuntimeError("load_config is broken")

    monkeypatch.setattr(config_sync, "load_config", broken)

    # `news_cluster_enabled` false was this example until S-C11 (20 Nov 2026) acknowledged it as a
    # deliberate row, which a bare `--apply` keeps; `max_trades_per_day` 7 is not.
    code, out, pg = _run(capsys, "--set", "max_trades_per_day=7")

    assert code == 0, out
    assert pg.rows() == {"max_trades_per_day": 7}
    assert "bare --apply deletes the row for max_trades_per_day" in out


# ----------------------------------------------------------------- credentials
@pytest.mark.parametrize("argv", [
    ["--set", f"supabase_db_url={DSN}"],                  # a credential, not JSON
    ["--set", f"openrouter_api_key={PASSWORD}"],          # a credential, not JSON
    ["--set", f"openrouter_api_key=\"{PASSWORD}\""],      # a credential, JSON, never shared
    ["--set", f"capital=\"{DSN}\""],                      # an address where a number goes
    ["--set", f"earnings_blackout_mode=\"{DSN}\""],       # an address where a mode goes
    ["--set", f"no_such_setting={DSN}"],
    ["--set", DSN],                                       # an address with no key at all
    ["--set", f"{USER}:{PASSWORD}@{HOST}"],
])
def test_a_credential_was_echoed_back_in_a_refusal(capsys, argv):
    """A refusal repeats what was typed. What is typed into a settings command is sometimes
    pasted from the wrong place, and an address or a key is never printed back."""
    code, out, pg = _run(capsys, *argv)

    assert code != 0 and pg.rows() == {} and pg.writes == []
    for secret in LEAKS:
        assert secret not in out, f"{secret!r} was echoed in {argv}"
    assert out.strip(), "the tool said nothing"


@pytest.mark.parametrize("scenario", ["written", "dry_run", "unreachable", "read_failed",
                                      "write_failed", "refused"])
def test_a_connection_string_was_printed(capsys, scenario):
    pg = _Pg({"capital": 5000.0}, connects=scenario != "unreachable")
    argv = ["--set", "capital=2500"]
    if scenario == "dry_run":
        argv.append("--dry-run")
    if scenario == "refused":
        argv = ["--set", "max_trades_per_day=0"]
    if scenario == "read_failed":
        pg.fail_when = lambda s, _pg: _ServerGone() if s.verb == "SELECT" else None
    if scenario == "write_failed":
        pg.fail_when = lambda s, _pg: _ServerGone() if s.verb == "INSERT" else None

    code, out, _ = _run(capsys, *argv, pg=pg)

    assert (code == 0) is (scenario in {"written", "dry_run"}), out
    assert out.strip(), "the tool said nothing"
    for secret in LEAKS:
        assert secret not in out, f"{secret!r} was printed in the {scenario} case"


# --------------------------------------- .env is read before the data directory is chosen
class _ScratchDotenv:
    """A scratch working directory with its own ``.env``, and two scratch data directories."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        self.monkeypatch = monkeypatch
        self.work = tmp_path / "work"
        self.in_dotenv = tmp_path / "data_named_in_dotenv"
        self.by_default = tmp_path / "data_named_by_default"
        for folder in (self.work, self.in_dotenv, self.by_default):
            folder.mkdir()
        for folder in (self.in_dotenv, self.by_default):
            (folder / "config_cache.json").write_text(json.dumps({"capital": 5000.0}))
        (self.work / ".env").write_text("")

    def set(self, name: str, value) -> None:
        """Put ``NAME=value`` in ``.env`` and make the name ABSENT from the environment.

        The autouse fixture above blanks every setting name, and ``load_dotenv`` fills only names
        that are absent, so a name this test means ``.env`` to supply has to be removed first.
        """
        with (self.work / ".env").open("a") as dotenv:
            dotenv.write(f"{name}={value}\n")
        self.monkeypatch.delenv(name, raising=False)


@pytest.fixture
def dotenv_names_the_data_dir(tmp_path, monkeypatch):
    """A scratch working directory whose ``.env`` is the ONLY place the data directory is named,
    and a built-in default that names a second scratch directory instead of ``~/.trading-bot``.

    Each directory holds a cache that says 5,000, so a rewrite shows which one was reached. The real
    ``_open_table`` is put back. ``load_dotenv`` writes into ``os.environ`` outside monkeypatch; the
    suite's ``_pristine_environment`` fixture puts that back after the test.
    """
    where = _ScratchDotenv(tmp_path, monkeypatch)
    where.set("TBOT_DATA_DIR", where.in_dotenv)
    monkeypatch.chdir(where.work)
    monkeypatch.setitem(DEFAULTS, "data_dir", str(where.by_default))
    monkeypatch.setattr(config_sync, "_open_table", _REAL_OPEN_TABLE)
    return where


def _cache_of(folder) -> dict:
    return json.loads((folder / "config_cache.json").read_text())


def test_a_data_dir_named_only_in_dotenv_was_not_where_the_cache_went(
        capsys, monkeypatch, dotenv_names_the_data_dir):
    """``app.build`` merges ``.env`` into the environment and only then reads the configuration.
    ``--set`` read the configuration first, so a ``TBOT_DATA_DIR`` that lives only in ``.env``
    pointed the cache update at the built-in directory: the file the bot reads kept the old value,
    and if Postgres is down at the next start, the old value runs."""
    where = dotenv_names_the_data_dir
    pg = _Pg({"capital": 5000.0})
    made = []

    def mirror(**kwargs):
        made.append(kwargs)
        return pg

    monkeypatch.setattr(postgres, "PostgresMirror", mirror)

    code = config_sync.main(["--set", "capital=2500"])
    out = capsys.readouterr().out

    assert code == 0, out
    assert _cache_of(where.in_dotenv) == {"capital": 2500.0}, "the cache the bot reads kept the row"
    assert _cache_of(where.by_default) == {"capital": 5000.0}, "the wrong cache was rewritten"
    assert made == [{"queue_path": where.in_dotenv / "mirror_queue.db"}], made


def test_a_clear_went_to_the_cache_in_the_wrong_directory(
        capsys, monkeypatch, dotenv_names_the_data_dir):
    """The same order sat in ``--apply``: it chose the cache before ``.env`` had been merged, so a
    row cleared from Postgres came back from the cache the bot reads on the first outage."""
    where = dotenv_names_the_data_dir
    pg = _Pg({"capital": 5000.0})
    monkeypatch.setattr(postgres, "PostgresMirror", lambda **kwargs: pg)

    config_sync.main(["--apply", "capital"], overlay={"capital": 5000.0})
    capsys.readouterr()

    assert _cache_of(where.in_dotenv) == {}, "the cache the bot reads kept the row"
    assert _cache_of(where.by_default) == {"capital": 5000.0}, "the wrong cache was cleared"


def test_a_check_compared_the_rows_with_a_configuration_that_left_out_dotenv(
        capsys, monkeypatch, dotenv_names_the_data_dir):
    """The check reads the configuration the bot reads, ``.env`` included. A row that says what
    ``.env`` already says is not drift; read the other way round, it was reported as a row that
    wins, and the remedy it printed cleared a row that did nothing."""
    where = dotenv_names_the_data_dir
    where.set("TBOT_MAX_TRADES_PER_DAY", 7)
    pg = _Pg({"max_trades_per_day": 7})
    monkeypatch.setattr(postgres, "PostgresMirror", lambda **kwargs: pg)

    code = config_sync.main([], overlay={"max_trades_per_day": 7})
    out = capsys.readouterr().out

    assert code == 0, out
    assert "agrees with the built-in configuration" in out, out
