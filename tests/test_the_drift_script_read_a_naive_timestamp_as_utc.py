"""The drift script guessed a zone for a naive timestamp, and divided by an empty table.

THE MISTAKE
    ``scripts/measure_struck_at_drift.py``'s ``_et`` promised "Eastern, and
    never a naive value" and then did ``x.replace(tzinfo=dt.UTC)`` -- the exact
    default-to-UTC CLAUDE.md s1 names as an error. Six more sites repeated the
    pattern inline on ``snapshot_ts`` and ``ingest_ts``. A naive row would have
    been shifted by the Eastern offset into or out of the session and the
    opening window, and every count built on that membership would have been
    wrong without a word said.

    Latent, measured: 0 of 6,818 ``chain_summary`` rows lack an offset and all
    230 book files carry ``timestamp[us, tz=UTC]`` for both columns. So the
    fix refuses a naive value rather than guessing, and costs no live row.

    Separately, ``store_counts`` printed ``100.0 * unmeasured / total`` with no
    guard while the line below it used ``max(1, nas)``. An empty
    ``chain_summary`` -- a fresh install -- raised ZeroDivisionError.
"""

from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import pathlib
import re
import sqlite3

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "measure_struck_at_drift.py"


@pytest.fixture(scope="module")
def drift():
    spec = importlib.util.spec_from_file_location("measure_struck_at_drift", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _store(home: pathlib.Path, rows: list[tuple]) -> None:
    (home / ".trading-bot").mkdir()
    con = sqlite3.connect(home / ".trading-bot" / "tbot.sqlite3")
    con.execute("create table chain_summary (snapshot_ts text, source text, "
                "data_age_s real, age_is_measured integer)")
    con.executemany("insert into chain_summary values (?,?,?,?)", rows)
    con.commit()
    con.close()


def _count(out: str, label: str) -> int:
    m = re.search(rf"^\s*{re.escape(label)}\s+([\d,]+)", out, re.MULTILINE)
    assert m, f"{label!r} not printed:\n{out}"
    return int(m.group(1).replace(",", ""))


def test_the_drift_script_refuses_a_naive_timestamp_instead_of_calling_it_utc(drift):
    naive = dt.datetime(2026, 9, 21, 13, 40)
    with pytest.raises(ValueError, match="naive"):
        drift._et(naive)
    with pytest.raises(ValueError, match="naive"):
        drift._aware(naive)


def test_a_naive_chain_summary_row_is_refused_not_shifted_into_the_session(
        drift, tmp_path, monkeypatch):
    # 13:40 read as UTC is 09:40 Eastern -- inside the session and inside the
    # opening window. Read as the Eastern wall clock it was, it is 13:40.
    # Either reading is a guess; the script must make neither.
    monkeypatch.setenv("HOME", str(tmp_path))
    _store(tmp_path, [("2026-09-21T13:40:00", "nasdaq_chain", 900.0, 0)])
    with pytest.raises(ValueError, match="naive"):
        drift.store_counts()


def test_no_site_in_the_drift_script_defaults_a_naive_value_to_utc():
    """Structural: the seven inline `replace(tzinfo=...)` sites must not return."""
    tree = ast.parse(SCRIPT.read_text())
    offenders = [
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute) and node.func.attr == "replace"
        and any(k.arg == "tzinfo" for k in node.keywords)
    ]
    assert offenders == [], (
        f"lines {offenders} attach a zone to a naive timestamp; use _aware(), "
        "which refuses instead of guessing")


def test_an_aware_timestamp_still_converts_to_the_eastern_clock(drift):
    """The other direction: the guard must not refuse a legitimate row."""
    utc = dt.datetime(2026, 9, 21, 13, 40, tzinfo=dt.UTC)
    local = drift._et(utc)
    assert (local.hour, local.minute) == (9, 40)
    assert drift._in_opening_window(local)
    assert drift._aware(utc) is utc


def test_aware_chain_summary_rows_are_counted_as_before(
        drift, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    _store(tmp_path, [
        ("2026-09-21T13:40:00+00:00", "nasdaq_chain", 900.0, 0),
        ("2026-09-21T09:40:00-04:00", "nasdaq_chain", 900.0, 0),
        ("2026-09-20T01:47:15+00:00", "cboe_delayed", 30.0, 1),
    ])
    drift.store_counts()
    out = capsys.readouterr().out
    assert _count(out, "chain_summary rows") == 3
    assert _count(out, "in-session rows") == 2


def test_an_empty_chain_summary_does_not_divide_by_zero(
        drift, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    _store(tmp_path, [])
    drift.store_counts()
    out = capsys.readouterr().out
    assert _count(out, "chain_summary rows") == 0
    assert "(0.0%)" in out
