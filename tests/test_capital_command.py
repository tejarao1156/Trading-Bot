"""``python -m tbot.capital``: the one place money is added or taken out (CAPITAL-CORE).

``docs/audit/research/capital-ledger.md`` section 4.6 and the red team. The
command writes the only rows the capital ledger has, so every way it can write a
wrong one is a money bug: a retry booked twice, a sign dropped, a fraction of a
cent rounded in, money taken from an open position, a write while the market is
open or the switch is off, a second process racing the first.

Each test is named after the mistake it prevents and was watched to fail with
that mistake reinstated.
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
import io
import math
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from tbot import capital
from tbot.storage.capital import AmountRefused, parse_amount
from tbot.storage.db import connect
from tbot.storage.trades import rebuild_portfolio
from tests._capital_cli_support import (
    add_open_position,
    collect_children,
    make_ledger,
    run_cli,
    table_rows,
)
from tests._capital_support import MONDAY_PREOPEN, SUNDAY_NOON, et

NIGHT = SUNDAY_NOON                                     # Sun 4 Oct 12:00 ET -> counts from Mon 5 Oct
MIGRATION = ("release-reserve", "175.11"), ("add", "135.82")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _state(tmp_path: Path):
    """The book a restart would rebuild from the ledger on disk."""
    conn = connect(tmp_path / "tbot.sqlite3")
    try:
        return rebuild_portfolio(conn, 1000.0)
    finally:
        conn.close()


# --------------------------------------------------------- amounts and signs
def test_a_fractional_cent_was_rounded_into_the_book(tmp_path):
    path = make_ledger(tmp_path)
    for bad in ("135.825", "135.8249", "0.001"):
        code, text = run_cli(tmp_path, "add", bad, now=NIGHT)
        assert code == 1 and "fraction of a cent" in text, (bad, text)
    for bad in ("1e3", "nan", "inf", "1,000", "$5", " ", "12abc", "٣", "5.", ".5"):
        code, _text = run_cli(tmp_path, "add", bad, now=NIGHT)
        assert code == 1, bad
    assert table_rows(path) == []
    assert parse_amount("135.82") == 13582
    assert parse_amount("135.8") == 13580
    assert parse_amount("100") == 10000
    assert parse_amount("0.01") == 1
    assert parse_amount("1000000") == 100_000_000
    with pytest.raises(AmountRefused):
        parse_amount("1000000.01")


def test_a_negative_deposit_was_booked_as_a_withdrawal(tmp_path):
    path = make_ledger(tmp_path)
    for signed in ("-135.82", "+135.82"):
        code, text = run_cli(tmp_path, "add", signed, now=NIGHT)
        assert code == 1 and "sign" in text and "remove" in text, text
    assert table_rows(path) == []


def test_a_zero_deposit_was_recorded(tmp_path):
    path = make_ledger(tmp_path)
    for zero in ("0", "0.00", "0.0"):
        code, text = run_cli(tmp_path, "add", zero, now=NIGHT)
        assert code == 1 and "greater than zero" in text, text
    assert table_rows(path) == []


# ------------------------------------------------------- idempotency and retry
def test_a_retried_deposit_was_booked_twice(tmp_path):
    path = make_ledger(tmp_path)
    code, text = run_cli(tmp_path, "add", "50", "--note", "top up", now=NIGHT)
    assert code == 0 and "recorded 1 row" in text, text
    again, text2 = run_cli(tmp_path, "add", "50", now=NIGHT + dt.timedelta(minutes=2))
    assert again == 0 and "already recorded" in text2 and "nothing written" in text2
    # The retry is NAMED, and recognised before anything is priced or validated:
    # the table of before/after figures is for a command that is about to write.
    assert "as event #1" in text2 and "Pass --again" in text2 and "before" not in text2, text2
    assert [r[1:] for r in table_rows(path)] == [("deposit", 5000, "2026-10-05")]
    # Same through a restart-sized gap, still the same effective date.
    run_cli(tmp_path, "add", "50", now=et(2026, 10, 4, 20, 0))
    assert len(table_rows(path)) == 1


def test_a_retried_release_was_refused_instead_of_reported_as_done(tmp_path):
    """A retry is recognised BEFORE it is validated against the book that already holds it.

    The natural key would dedupe the INSERT of a retried deposit on its own, so a
    deposit cannot tell the two apart. A release or a withdrawal can: it is checked
    against what the book has left, and the first run used that up. `release-reserve
    175.11` empties the reserve; typed a second time (a flaky terminal, a re-run
    after an ambiguous exit) it would be validated against a reserve of $0.00 and
    REFUSED -- exit 1, "the most that can be released is $0.00" -- for a command
    that had in fact succeeded, and the operator would be left to wonder whether
    the money moved. Same for a withdrawal that took most of the cash.
    """
    path = make_ledger(tmp_path)
    assert run_cli(tmp_path, "release-reserve", "175.11", now=NIGHT)[0] == 0
    code, text = run_cli(tmp_path, "release-reserve", "175.11",
                         now=NIGHT + dt.timedelta(minutes=2))
    assert code == 0 and "already recorded" in text and "as event #1" in text, (code, text)
    assert [r[1:3] for r in table_rows(path)] == [("reserve_release", 17511)]

    other = make_dir(tmp_path, "other")
    assert run_cli(other, "remove", "600", now=NIGHT)[0] == 0
    code, text = run_cli(other, "remove", "600", now=NIGHT + dt.timedelta(minutes=2))
    assert code == 0 and "already recorded" in text and "as event #" in text, (code, text)
    assert [r[1] for r in table_rows(other / "tbot.sqlite3")] == [
        "reserve_release", "withdrawal"]


def test_a_second_deposit_of_the_same_amount_was_swallowed_as_a_retry(tmp_path):
    path = make_ledger(tmp_path)
    run_cli(tmp_path, "add", "50", now=NIGHT)
    code, text = run_cli(tmp_path, "add", "50", "--again", now=NIGHT)
    assert code == 0 and "recorded 1 row" in text, text
    run_cli(tmp_path, "add", "50", "--again", now=NIGHT)           # a third, by intent
    run_cli(tmp_path, "add", "75", now=NIGHT)                       # a different amount
    keys = [r[0] for r in table_rows(path)]
    assert keys == ["2026-10-05:add:5000:0", "2026-10-05:add:5000:again-1:0",
                    "2026-10-05:add:5000:again-2:0", "2026-10-05:add:7500:0"]
    assert _state(tmp_path).cash == pytest.approx(
        rebuild_portfolio(connect(tmp_path / "tbot.sqlite3"), 1000.0,
                          capital_events=[]).cash + 50 * 3 + 75)


def test_a_retry_that_crossed_a_session_boundary_booked_a_second_deposit(tmp_path):
    """Red team (low): the natural key contains the effective date, so a retry that
    crosses a session boundary (09:25 attempt, 16:30 re-run) is a different key.
    The command refuses the same verb and amount within twelve hours unless the
    operator says it is another one."""
    path = make_ledger(tmp_path)
    assert run_cli(tmp_path, "add", "135.82", now=et(2026, 10, 5, 9, 25))[0] == 0
    code, text = run_cli(tmp_path, "add", "135.82", now=et(2026, 10, 5, 16, 30))
    assert code == 1 and "--again" in text and "last 12 hours" in text, text
    assert len(table_rows(path)) == 1
    # A routine daily top-up, 24 hours later, is not a retry.
    assert run_cli(tmp_path, "add", "135.82", now=et(2026, 10, 6, 9, 25))[0] == 0
    assert [r[3] for r in table_rows(path)] == ["2026-10-05", "2026-10-06"]
    # And --again overrides the guard on purpose.
    assert run_cli(tmp_path, "add", "135.82", "--again", now=et(2026, 10, 6, 16, 30))[0] == 0
    assert len(table_rows(path)) == 3


def test_two_capital_commands_at_once_wrote_two_rows(tmp_path):
    """Two PROCESSES racing for the write lock: both land, neither is lost or doubled.

    A smoke test of the real thing -- four interpreters, one ledger. Different
    amounts make rows; the same command twice makes one. It cannot show that the
    transaction is what keeps them apart (these amounts do not depend on each
    other); the test below does.
    """
    from tests._child_python import child_env

    make_ledger(tmp_path)
    code = (
        "import datetime as dt, sys\n"
        "from tbot import capital\n"
        "from zoneinfo import ZoneInfo\n"
        "now = dt.datetime(2026, 10, 4, 12, 0, tzinfo=ZoneInfo('America/New_York'))\n"
        "raise SystemExit(capital.main(sys.argv[1:], now=now))\n")
    env = child_env({**__import__("os").environ, "TBOT_DATA_DIR": str(tmp_path)})
    procs = [subprocess.Popen([sys.executable, "-c", code, "add", amount],
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
             for amount in ("10", "20", "20", "30")]
    outputs = collect_children(procs)
    assert [p.returncode for p in procs] == [0, 0, 0, 0], outputs
    rows = table_rows(tmp_path / "tbot.sqlite3")
    assert sorted(r[2] for r in rows) == [1000, 2000, 3000], rows


def test_two_commands_each_valid_alone_overdrew_the_reserve_together(tmp_path, monkeypatch):
    """Two commands racing for the reserve: the second is checked against the book that holds the first.

    Releasing $100.00 and releasing $90.00 are each fine against the $175.11
    reserve ALONE; together they would take $190.00 out of it. The check and the
    insert are one `BEGIN IMMEDIATE` transaction, so the second command cannot read
    the ledger until the first has committed, and finds a reserve of $75.11. Without
    the transaction the second reads the ledger while the first sits between its
    check and its insert, passes the same check, and both rows land: a negative
    reserve at the next restart (which the replay then refuses, so the book the bot
    traded on and the book it rebuilds disagree).

    Deterministic, not a lucky interleaving. The first command is held between its
    check and its insert (the hook below) while the second is started. It is
    released only when the second has FINISHED (nothing held it back: it raced
    straight through) or has been stuck behind the first's write lock for half a
    second (the lock is doing its job).
    """
    from tbot.storage import capital as storage_capital

    path = make_ledger(tmp_path)
    real_insert = storage_capital.insert_capital_events
    began_at: list[float] = []
    done: dict[str, tuple[int, str]] = {}

    class _Spy(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            if (threading.current_thread().name == "cc-second"
                    and str(sql).strip().upper().startswith("BEGIN")):
                began_at.append(time.monotonic())
            return super().execute(sql, *args, **kwargs)

    def open_spy(ledger):
        conn = sqlite3.connect(str(ledger), isolation_level=None, check_same_thread=False,
                               factory=_Spy)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def run(name: str, amount: str) -> None:
        buf = io.StringIO()
        code = capital.main(["release-reserve", amount], now=NIGHT, out=buf,
                            environ={"TBOT_DATA_DIR": str(tmp_path)})
        done[name] = (code, buf.getvalue())

    second = threading.Thread(target=run, args=("second", "90"), name="cc-second")

    def held_insert(conn, rows):
        if threading.current_thread().name == "cc-first":
            second.start()
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if not second.is_alive():
                    break                                    # nothing held the second back
                if began_at and time.monotonic() - began_at[0] > 0.5:
                    break                                    # held behind the first's write lock
                time.sleep(0.01)
        return real_insert(conn, rows)

    monkeypatch.setattr(capital, "_open_writable", open_spy)
    monkeypatch.setattr(storage_capital, "insert_capital_events", held_insert)
    first = threading.Thread(target=run, args=("first", "100"), name="cc-first")
    first.start()
    first.join()
    if second.ident is not None:
        second.join()

    assert done["first"][0] == 0, done["first"]
    rows = table_rows(path)
    assert [r[1:3] for r in rows] == [("reserve_release", 10000)], (
        f"two releases that together exceed the reserve were both recorded: {rows}")
    code, text = done["second"]
    assert code == 1 and ("$75.11" in text or "could not be read or written" in text), (
        "the second command should have been checked against the first's result", done)
    conn = connect(path)
    try:
        book = rebuild_portfolio(conn, 1000.0)
    finally:
        conn.close()
    assert book.reserve > 0 and book.capital_refusals == {}, (
        "the ledger holds a row the replay refuses")


# ------------------------------------------------------ dry run, switch, safety
def _watch_writability(monkeypatch) -> list[tuple[str, bool]]:
    """Record, for each entry point, whether the connection it was handed CAN write.

    A hash of the ledger file cannot tell: in WAL mode a write lands in the `-wal`
    file and the main file's bytes and mtime stay put. So the connection is asked
    directly, with a statement that only a writable connection survives.
    """
    seen: list[tuple[str, bool]] = []

    def spy(name: str) -> None:
        real = getattr(capital, name)

        def wrapper(conn, *args, **kwargs):
            try:
                conn.execute("CREATE TABLE zz_writability_probe (x)")
                conn.execute("DROP TABLE zz_writability_probe")
                writable = True
            except sqlite3.OperationalError:
                writable = False
            seen.append((name, writable))
            return real(conn, *args, **kwargs)

        monkeypatch.setattr(capital, name, wrapper)

    for entry in ("_status", "_list", "_write"):
        spy(entry)
    return seen


def test_a_dry_run_wrote_a_row(tmp_path, monkeypatch):
    path = make_ledger(tmp_path)
    before = (_sha(path), path.stat().st_mtime_ns)
    seen = _watch_writability(monkeypatch)
    code, text = run_cli(tmp_path, "add", "135.82", "--dry-run", now=NIGHT)
    assert code == 0 and "dry run: nothing was written" in text, text
    assert "before" in text and "after" in text and "per-trade cap" in text
    assert table_rows(path) == []
    assert (_sha(path), path.stat().st_mtime_ns) == before, "a dry run touched the ledger file"
    assert seen == [("_write", False)], (
        "a dry run was handed a connection that can write (and so takes the write lock "
        "the bot's own cycle waits on)")
    # The probe is not vacuous: a real command's connection CAN write.
    assert run_cli(tmp_path, "add", "135.82", now=NIGHT)[0] == 0
    assert seen[-1] == ("_write", True), seen


def test_the_capital_command_wrote_while_switched_off(tmp_path):
    path = make_ledger(tmp_path)
    code, text = run_cli(tmp_path, "add", "50", now=NIGHT,
                         env={"TBOT_CAPITAL_EVENTS_ENABLED": "false"})
    assert code == 1 and "capital_events_enabled is false" in text, text
    assert table_rows(path) == []
    # The read-only subcommands still answer, and say it is off.
    code, text = run_cli(tmp_path, "status", now=NIGHT,
                         env={"TBOT_CAPITAL_EVENTS_ENABLED": "false"})
    assert code == 0 and "OFF" in text


def test_the_command_created_a_ledger_or_a_table(tmp_path):
    code, text = run_cli(tmp_path, "add", "50", now=NIGHT)
    assert code == 1 and "no ledger" in text
    assert not (tmp_path / "tbot.sqlite3").exists(), "the command created a ledger"

    path = make_ledger(tmp_path)
    conn = connect(path)
    conn.execute("DROP TABLE capital_event")
    conn.close()
    code, text = run_cli(tmp_path, "add", "50", now=NIGHT)
    assert code == 1 and "Restart the bot once" in text, text
    conn = connect(path)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name='capital_event'").fetchall() == []
    conn.close()


def test_status_and_list_wrote_to_the_ledger(tmp_path, monkeypatch):
    path = make_ledger(tmp_path)
    run_cli(tmp_path, "add", "50", now=NIGHT)
    stamp = (_sha(path), path.stat().st_mtime_ns)
    seen = _watch_writability(monkeypatch)
    for sub in ("status", "list"):
        code, text = run_cli(tmp_path, sub, now=NIGHT)
        assert code == 0 and text
    assert (_sha(path), path.stat().st_mtime_ns) == stamp
    assert seen == [("_status", False), ("_list", False)], (
        "status and list were handed a connection that can write: they create the "
        "-wal and take locks on a ledger the running bot owns")


# --------------------------------------------------------- what the money means
def test_a_withdrawal_took_money_that_was_in_an_open_position(tmp_path):
    path = make_ledger(tmp_path)
    add_open_position(path, price=1.50)                    # $150 of the book is in a position
    pf = rebuild_portfolio(connect(path), 1000.0)
    assert [p.occ_symbol for p in pf.open_positions] == ["TSLA261009C00380000"]
    cash = pf.cash
    assert cash == pytest.approx(864.19 - 150.05, abs=0.01)

    code, text = run_cli(tmp_path, "remove", "720", now=NIGHT)
    assert code == 1 and "neither in an open position nor in the reserve" in text, text
    assert f"${math.floor(cash * 100) / 100:,.2f}" in text, (
        "the refusal must state the most it would accept")
    assert table_rows(path) == []

    code, text = run_cli(tmp_path, "remove", "100", "--dry-run", now=NIGHT)
    assert code == 0, text
    assert "Open book:" not in text, "banked profit left the position inside its cap"
    # Taking money out of the FLOAT shrinks the caps under a position that fitted
    # before: the command says so, and does not touch the position.
    code, text = run_cli(tmp_path, "remove", "300", "--from-float", "--dry-run", now=NIGHT)
    assert code == 0 and "Open book:" in text and "new entries" in text, text
    assert "TSLA261009C00380000 holds $150.00" in text


def test_a_deposit_with_a_position_open_changed_the_position(tmp_path):
    path = make_ledger(tmp_path)
    add_open_position(path, price=2.00)
    before = rebuild_portfolio(connect(path), 1000.0)
    code, text = run_cli(tmp_path, "add", "135.82", now=NIGHT)
    assert code == 0, text
    after = rebuild_portfolio(connect(path), 1000.0)
    assert after.positions == before.positions, "a deposit touched an open position"
    assert after.cash == pytest.approx(before.cash + 135.82)
    assert after.float_amount == pytest.approx(before.float_amount + 135.82)


def test_taking_out_profit_shrank_the_trading_size(tmp_path):
    """`remove` takes the reserve first: banked profit goes, the trading base stays."""
    path = make_ledger(tmp_path)
    base = rebuild_portfolio(connect(path), 1000.0)
    assert base.reserve == pytest.approx(175.110361, abs=1e-6)

    code, text = run_cli(tmp_path, "remove", "50", now=NIGHT)
    assert code == 0, text
    kinds = [(r[1], r[2]) for r in table_rows(path)]
    assert kinds == [("reserve_release", 5000), ("withdrawal", 5000)], kinds
    after = rebuild_portfolio(connect(path), 1000.0)
    assert after.cash == pytest.approx(base.cash - 50.0)
    assert after.reserve == pytest.approx(base.reserve - 50.0)
    assert after.float_equity(None) == pytest.approx(base.float_equity(None)), (
        "taking out banked profit shrank the trading size")

    # --from-float takes it from the float alone, and the trading size shrinks.
    other = tmp_path / "other"
    other.mkdir()
    make_ledger(other)
    code, text = run_cli(other, "remove", "50", "--from-float", now=NIGHT)
    assert code == 0, text
    assert [r[1] for r in table_rows(other / "tbot.sqlite3")] == ["withdrawal"]
    float_only = rebuild_portfolio(connect(other / "tbot.sqlite3"), 1000.0)
    assert float_only.float_equity(None) == pytest.approx(base.float_equity(None) - 50.0)
    assert float_only.reserve == pytest.approx(base.reserve)


def test_a_withdrawal_armed_the_drawdown_halt_by_accident_at_the_command(tmp_path):
    """The command refuses a withdrawal that would put the book at the halt level."""
    path = make_ledger(tmp_path)
    code, text = run_cli(tmp_path, "remove", "650", "--from-float", now=NIGHT)
    assert code == 1 and "arm the halt by accident" in text, text
    assert table_rows(path) == []
    code, text = run_cli(tmp_path, "remove", "600", "--from-float", now=NIGHT)
    assert code == 0, text


def test_a_release_larger_than_the_reserve_was_accepted_by_the_command(tmp_path):
    path = make_ledger(tmp_path)
    code, text = run_cli(tmp_path, "release-reserve", "175.12", now=NIGHT)
    assert code == 1 and "$175.11" in text, text
    assert table_rows(path) == []
    code, text = run_cli(tmp_path, "release-reserve", "175.11", now=NIGHT)
    assert code == 0, text


def test_a_fat_finger_deposit_was_accepted(tmp_path):
    """Red team (low): `add 13582` for 135.82 passed every check."""
    path = make_ledger(tmp_path)
    code, text = run_cli(tmp_path, "add", "13582", now=NIGHT)
    assert code == 1 and "--allow-large" in text and "misplaced decimal" in text, text
    assert table_rows(path) == []
    assert run_cli(tmp_path, "add", "13582", "--allow-large", "--dry-run", now=NIGHT)[0] == 0
    assert run_cli(tmp_path, "add", "1000", now=NIGHT)[0] == 0, (
        "a deposit equal to the float is a legitimate doubling")


def test_a_note_with_an_email_reached_the_mirror(tmp_path):
    """The note is mirrored to a third party: no names, emails or account numbers."""
    path = make_ledger(tmp_path)
    for bad in ("sent by someone@example.com", "acct 123456789", "x" * 201):
        code, text = run_cli(tmp_path, "add", "10", "--note", bad, now=NIGHT)
        assert code == 1, (bad, text)
    assert table_rows(path) == []
    assert run_cli(tmp_path, "add", "10", "--note", "top up to 1000", now=NIGHT)[0] == 0
    conn = connect(path)
    row = conn.execute("SELECT note, source, config_capital_cents FROM capital_event").fetchone()
    assert tuple(row) == ("top up to 1000", "cli", 100000)
    conn.close()


# ----------------------------------------------------- the migration, to the cent
def test_the_migration_commands_left_the_book_the_operator_asked_for(tmp_path):
    """The exact sequence in the design: release 175.11, then add 135.82."""
    path = make_ledger(tmp_path)
    status_before = run_cli(tmp_path, "status", now=NIGHT)[1]
    assert "$864.19" in status_before and "$175.11" in status_before
    assert "$689.08" in status_before and "$172.2698" in status_before

    for verb, amount in MIGRATION:
        dry = run_cli(tmp_path, verb, amount, "--note", "reset the book to 1000",
                      "--dry-run", now=NIGHT)
        assert dry[0] == 0, dry[1]
        assert len(table_rows(path)) == (0 if verb == "release-reserve" else 1)
        code, text = run_cli(tmp_path, verb, amount, "--note", "reset the book to 1000",
                             now=NIGHT)
        assert code == 0, text
    code, status = run_cli(tmp_path, "status", now=NIGHT)
    assert code == 0
    for expected in ("$1,000.01", "$0.00", "$1,310.93", "$250.0000", "23.72%", "$262.19",
                     "next session: 2026-10-05"):
        assert expected in status, (expected, status)
    pf = _state(tmp_path)
    assert pf.float_equity(None) == pytest.approx(1000.009158, abs=1e-6)
    assert round(pf.cash, 2) == 1000.01 and round(pf.reserve, 2) == 0.0
    # The directions are named, not hidden.
    dry = run_cli(tmp_path, "add", "1", "--dry-run", "--again", now=NIGHT)[1]
    assert "before" in dry
    release_dry = run_cli(make_dir(tmp_path, "fresh"), "release-reserve", "175.11",
                          "--dry-run", now=NIGHT)[1]
    assert "(looser)" in release_dry, release_dry


def make_dir(tmp_path: Path, name: str) -> Path:
    d = tmp_path / name
    d.mkdir()
    make_ledger(d)
    return d


def test_the_book_was_reset_to_a_cap_the_dry_run_did_not_warn_about(tmp_path):
    """add 135.81 leaves the cap a hair under $250; the dry run says R2 will refuse $250."""
    release = run_cli(tmp_path, "status", now=NIGHT)                # no ledger yet: refused
    assert release[0] == 1
    make_ledger(tmp_path)
    assert run_cli(tmp_path, "release-reserve", "175.11", now=NIGHT)[0] == 0
    code, text = run_cli(tmp_path, "add", "135.81", "--dry-run", now=NIGHT)
    assert code == 0 and "WARNING: the per-trade cap is $249.9998" in text, text
    assert "strict >" in text
    code, text = run_cli(tmp_path, "add", "135.82", "--dry-run", now=NIGHT)
    assert code == 0 and "WARNING: the per-trade cap" not in text, text


def test_a_list_showed_a_row_the_bot_would_not_apply_as_if_it_had(tmp_path):
    path = make_ledger(tmp_path)
    run_cli(tmp_path, "add", "50", now=NIGHT)
    conn = connect(path)
    conn.execute(
        "INSERT INTO capital_event (event_key, batch_key, kind, amount_cents, effective_date, "
        "recorded_at, note, source) VALUES ('x:0', 'x', 'deposit', 7700, '2026-10-05', "
        "'2026-10-05T15:00:00+00:00', 'by hand', 'test')")        # Mon 11:00 ET: mid-session
    conn.close()
    code, text = run_cli(tmp_path, "list", now=NIGHT)
    assert code == 0
    assert "[applied]" in text and "NOT applied" in text and "inside a regular session" in text
    assert "started with $1,000.00" in text


def test_a_halt_latched_when_money_was_added_said_nothing(tmp_path):
    from tbot.risk.drawdown import FILENAME, DrawdownHalt, FloatState

    make_ledger(tmp_path)
    state = FloatState(float_amount=1000.0, reserve=0.0, equity=100.0, float_equity=100.0,
                       realised_float_equity=100.0, halt_fraction=0.8, halt_level=200.0)
    assert DrawdownHalt(tmp_path / FILENAME).arm(
        state, dt.datetime(2026, 10, 1, 15, 0, tzinfo=dt.UTC))
    code, text = run_cli(tmp_path, "add", "10", "--dry-run", now=NIGHT)
    assert code == 0
    assert "A drawdown halt is latched" in text and "does not lift it" in text
    assert "python -m tbot.risk.drawdown --clear" in text
    assert "Do not change the `capital` setting" in text


# --------------------------------------------------------------- the interface
def test_the_command_help_hid_the_defaults(capsys):
    with pytest.raises(SystemExit) as stop:
        capital.main(["--help"])
    assert stop.value.code == 0
    text = capsys.readouterr().out
    for phrase in ("reserve first", "per POSITION as well as per order", "R7",
                   "regular session", "ADDS to the float", "withdrawal is on record",
                   "no names, no email addresses", "do not change", "BEGIN IMMEDIATE"):
        assert phrase in text.replace("\n", " ") or phrase in text, phrase


def test_a_usage_error_exited_zero(tmp_path):
    for argv in (["add"], ["bogus"], []):
        with pytest.raises(SystemExit) as stop:
            capital.main(argv, now=NIGHT, out=io.StringIO(),
                         environ={"TBOT_DATA_DIR": str(tmp_path)})
        assert stop.value.code == 2


def test_a_naive_clock_was_read_as_utc_by_the_command(tmp_path):
    make_ledger(tmp_path)
    with pytest.raises(ValueError):
        capital.main(["status"], now=dt.datetime(2026, 10, 4, 12, 0), out=io.StringIO(),
                     environ={"TBOT_DATA_DIR": str(tmp_path)})


def test_the_capital_command_became_a_dashboard_route():
    """The dashboard stays read-only (CLAUDE.md section 7).

    No route of the web app accepts a write, and nothing under ``tbot.web`` imports
    the command or a function that inserts a capital row. The web layer may READ
    the table; it may never write it.
    """
    from tbot.web.api import DashboardState, create_app

    app = create_app(DashboardState())
    pinned_write_paths = {"/api/long_term/council_proposals/{key}/apply",
                           "/api/long_term/council_proposals/{key}/dismiss",
                           "/api/manual_close/{occ_symbol}/request",
                           "/api/run_now_request"}
    for route in app.routes:
        methods = getattr(route, "methods", None) or set()
        if route.path in pinned_write_paths:
            assert methods - {"GET", "HEAD", "OPTIONS"} == {"POST"}, (route.path, methods)
            continue
        assert methods <= {"GET", "HEAD"}, (route.path, methods)
    root = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web"
    forbidden = ("tbot.capital", "from tbot import capital", "insert_capital_events",
                 "record_capital_events")
    # The web layer includes long_term's own page reader, which moved under
    # tbot.paper_trading.web (segregation F, 11 Nov 2026).
    for source in [*root.rglob("*.py"),
                   *(root.parent / "paper_trading" / "web").rglob("*.py")]:
        text = source.read_text()
        for needle in forbidden:
            assert needle not in text, f"{source.name} reaches the capital writer: {needle}"
    # And the reverse: the command imports nothing from the web layer.
    imported = set()
    for node in ast.walk(ast.parse((root.parent / "capital.py").read_text())):
        if isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
            imported.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert not [m for m in imported
                if m.startswith(("tbot.web", "tbot.paper_trading.web"))], imported


def test_the_defaults_state_every_recommended_choice():
    """The command's docstring is its help: the five recommended defaults, and the rollback."""
    doc = capital.__doc__
    assert "remove`` takes the reserve first" in doc
    assert "per POSITION as well as per order" in doc
    assert "stays at 5% of the configured" in doc
    assert "refused during the regular session" in doc
    assert "A release ADDS to the float" in doc
    assert "Rollback is not a free undo once a withdrawal is on record" in doc
    assert "Exit codes" in doc
    assert MONDAY_PREOPEN  # the fixture times used above are calendar facts, not literals
