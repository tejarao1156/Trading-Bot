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

Nothing here opens the real settings table, reads ``.env`` or touches ``~/.trading-bot``: every call
hands ``main`` its own table, and ``_open_table`` is replaced by a function that fails the test.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import re
import sqlite3
from dataclasses import dataclass

import pytest

from tbot.config import load_config, standing_rollback_rows
from tbot.storage import config_sync, config_table
from tbot.storage.config_table import ConfigTable

NEWS = "news_cluster_enabled"
DEFAULT_NOTE = "set by config_sync --set"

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
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.execute(ConfigTable.DDL)
        for key, value in (rows or {}).items():
            self.db.execute(
                "INSERT INTO bot_config (key, value_json, category, note, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (key, json.dumps(value), category, "seeded by an earlier boot",
                 "2026-11-02T01:00:00.000000+00:00"))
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
    def refuse(config):
        raise AssertionError("the test opened the real settings table")
    monkeypatch.setattr(config_sync, "_open_table", refuse)


# ------------------------------------------------- refused together, or not at all
def test_an_invalid_pair_let_the_valid_ones_be_written(capsys):
    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", "max_trades_per_day=0", "capital=2500")

    assert code != 0
    assert pg.rows() == {}, "one refused pair must stop all of them"
    assert pg.writes == [], "no statement may reach the table while any pair is refused"
    assert "max_trades_per_day" in out and "outside the safe range" in out
    assert "nothing was written" in out


def test_a_refusal_needed_the_database(capsys):
    """Checking a value is a local act. A refusal must not dial Postgres to be told off."""
    pg = _Pg()
    code, _out, pg = _run(capsys, "--set", "max_trades_per_day=0", pg=pg)

    assert code != 0
    assert pg.connect_calls == 0 and pg.seen == []


@pytest.mark.parametrize("pair", [
    "max_position_fraction=0.9",       # over the ceiling of 0.50
    "max_position_fraction=0.0001",    # under the floor of 0.01
    "max_cost_per_contract=99999",
    "max_trades_per_day=501",
    "cycle_seconds=1",
])
def test_a_value_outside_its_bounds_was_clamped_instead_of_refused(capsys, pair):
    key = pair.split("=")[0]
    code, out, pg = _run(capsys, "--set", pair)

    assert code != 0
    assert key not in pg.rows(), f"{pair} was written, perhaps clamped"
    assert pg.writes == []
    assert "outside the safe range" in out and "refused rather than clamped" in out


@pytest.mark.parametrize("pair", [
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
])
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


@pytest.mark.parametrize("pair, reason", [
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
])
def test_a_row_the_reader_cannot_use_was_written(capsys, pair, reason):
    key = pair.split("=")[0]
    code, out, pg = _run(capsys, "--set", pair)

    assert code != 0, reason
    assert key not in pg.rows(), reason
    assert pg.writes == [], reason
    assert key in out, f"the refusal did not name the key ({reason})"


@pytest.mark.parametrize("pairs", [
    ("single_leg_delta_min=0.9", "single_leg_delta_max=0.5"),
    ("spread_width_min=100", "spread_width_max=20"),
    ("opening_drive_first_entry_min=60", "opening_drive_end_min=30"),
])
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


@pytest.mark.parametrize("token", ["capital", "=5", "capital 5", " "])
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

    assert code != 0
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

    assert code != 0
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


def test_the_old_value_was_not_shown(capsys):
    pg = _Pg({"capital": 5000.0})

    code, out, pg = _run(capsys, "--set", "capital=2500", f"{NEWS}=false", pg=pg)

    assert code == 0, out
    assert re.search(r"capital: 5000\.0 \(settings row\) -> 2500\.0", out), out
    assert re.search(rf"{NEWS}: true \(built-in default, no row\) -> false", out), out
    assert "takes effect at the next start" in out
    assert pg.rows() == {"capital": 2500.0, NEWS: False}


def test_an_unreadable_row_stopped_the_fix(capsys):
    """The tool is run to repair a configuration, often because something is already wrong."""
    pg = _Pg()
    pg.db.execute("INSERT INTO bot_config (key, value_json, updated_at) VALUES (?, ?, ?)",
                  ("capital", "{not json", "2026-11-02T01:00:00.000000+00:00"))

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
    def open_table(config):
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

    def open_table(config):
        opened.append(config)
        return _Table(pg)

    monkeypatch.setattr(config_sync, "_open_table", open_table)

    code = config_sync.main(["--set", f"{NEWS}=false"])
    out = capsys.readouterr().out

    assert code == 0, out
    assert len(opened) == 1 and "data_dir" in opened[0]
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


def test_a_missing_cache_was_created_from_nothing(capsys, tmp_path):
    """No cache means this host never loaded the table. A cache holding only the new row would
    pass for the whole table during an outage."""
    cache = tmp_path / "config_cache.json"

    code, out, _ = _run(capsys, "--set", f"{NEWS}=false", cache=cache)

    assert code == 0, out
    assert not cache.exists()


@pytest.mark.parametrize("content", ["{not json", "[1, 2]"])
def test_an_unreadable_cache_looked_like_success(capsys, tmp_path, content):
    cache = tmp_path / "config_cache.json"
    cache.write_text(content)

    code, out, pg = _run(capsys, "--set", f"{NEWS}=false", cache=cache)

    assert pg.rows() == {NEWS: False}, "the table is the truth and was written"
    assert code != 0, "the stale cache would restore the old value in an outage"
    assert "local settings cache" in out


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
    (f"{NEWS}=false", True),                  # differs from the built-in value, no rollback
    ("capital=2500", True),
    (f"{NEWS}=true", False),                  # the same as the built-in value: not drift
    ("quick_profit_fraction=0", False),       # a documented rollback row: kept by a bare --apply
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
