"""A signal reading never said the capability level it was made at (CAPABILITY-LEVEL-SRC, F3, 25 Nov 2026).

`signal_reading` has had a `capability_level` column since schema v9 (27 Sep 2026), and
`record_reading(..., capability_level=None)` has had the parameter ever since: its docstring says "no caller
passes them yet ... wiring the real values through from the cycle is build group L4's job". The one caller,
`Application._record_signal_readings`, never passed it, so all 5,650 rows of the ledger on 24 Nov 2026 read NULL
and a later reader that wants to split the desk's readings by level cannot (the research brief of 24 Nov 2026,
section 4, F3). The level of the cycle is `result.level`, set from the ladder right after it is evaluated.

Record only. Nothing reads the column: `due_readings`, `resolve_reading` and `score_by_tag` select named
columns that do not include it, and `ReadingRow` has no such field. A reader that appears later must say what it
does with the rows written before this change, which stay NULL ("unknown", never "L3").

Every test is named after the mistake it guards.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib
import re

import pytest

import tbot.app as app_mod
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.storage.signal_reading import ReadingRow

NOW = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)
ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture()
def app(tmp_path):
    a = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    yield a
    a.close()


def _snap(at: dt.datetime = NOW) -> ChainSnapshot:
    return ChainSnapshot(source="webull_chain", snapshot_ts=at, ingest_ts=at, spot=350.0, quotes=[])


def _levels_written(app, level, readings=None) -> dict[str, str | None]:
    """Run the REAL `_record_signal_readings` for one cycle at ``level`` and read the table back."""
    result = CycleResult(at=NOW, level=level, market_open=True)
    result.signal_readings.extend(readings or [("momentum", "up", 0.40, False),
                                               ("conviction", "down", 0.30, True)])
    app._record_signal_readings(result, _snap())
    rows = app.conn.execute("SELECT tag, capability_level FROM signal_reading").fetchall()
    return {r["tag"]: r["capability_level"] for r in rows}


# ------------------------------------------------------------------ the mistake
@pytest.mark.parametrize("level, label", [
    (Level.L4_FULL, "L4"), (Level.L3_REDUCED, "L3"), (Level.L2_DEFENSIVE, "L2"),
    (Level.L1_FROZEN, "L1"), (Level.L0_HALTED, "L0")])
def test_a_signal_reading_never_said_the_level_it_was_made_at(app, level, label):
    """Every level the ladder can declare reaches the row as its short label, for every reading of the
    cycle: "L3", not "L3_REDUCED" and not NULL. (The labels are what `decision.capability_level` and the
    lab already store: `str(level).split("_")[0]`.)"""
    stored = _levels_written(app, level)
    assert stored == {"momentum": label, "conviction": label}, stored


def test_only_the_first_reading_of_a_cycle_carried_its_level(app):
    """Three readings, one cycle: all three say the level. A fix that passed the level to one call only,
    or to the shock reading alone, would leave the desk's own rows NULL."""
    readings = [("momentum", "up", 0.4, False), ("conviction", "down", 0.3, False),
                ("mean_reversion", "up", 0.2, False)]
    stored = _levels_written(app, Level.L4_FULL, readings)
    assert set(stored) == {"momentum", "conviction", "mean_reversion"}
    assert set(stored.values()) == {"L4"}, stored


def test_an_unknown_level_was_written_as_the_word_none(app):
    """Unknown is not zero, and it is not the text "None" or a guess: a cycle whose level cannot be read
    stores NULL, which the schema's own comment calls "unknown = never counted". `str(None).split("_")[0]`
    is "None", which is what the one-liner the other call sites use would have written."""
    odd_levels = [None, "", "banana", 3, "L3_REDUCED"]    # the last is a level NAME, not one of the five labels
    for i, odd in enumerate(odd_levels, start=1):
        at = NOW + dt.timedelta(minutes=5 * i)     # the row is unique on (cycle_at, tag, horizon)
        result = CycleResult(at=at, level=odd, market_open=True)   # type: ignore[arg-type]
        result.signal_readings.append(("momentum", "up", 0.4, False))
        app._record_signal_readings(result, _snap(at))
    rows = app.conn.execute(
        "SELECT capability_level FROM signal_reading ORDER BY cycle_at").fetchall()
    assert [r["capability_level"] for r in rows] == [None] * len(odd_levels)


def test_a_retried_cycle_left_the_old_level_beside_the_new_readings(app):
    """The row is idempotent on `(cycle_at, tag, horizon_min)` and an upsert rewrites every column, the
    level included (`record_reading`'s DO UPDATE SET). The clause has existed since schema v9 and no test
    ever drove it with a level, because no caller passed one. A retry of one cycle at the level the ladder
    then held says that level."""
    first = _levels_written(app, Level.L3_REDUCED)
    assert set(first.values()) == {"L3"}
    again = _levels_written(app, Level.L4_FULL)
    assert set(again.values()) == {"L4"}, again


@pytest.mark.parametrize("value, label", [
    (Level.L4_FULL, "L4"), (Level.L3_REDUCED, "L3"), (Level.L2_DEFENSIVE, "L2"),
    (Level.L1_FROZEN, "L1"), (Level.L0_HALTED, "L0"), ("L4", "L4"), ("L0", "L0"),
    ("L3_REDUCED", None), ("L5", None), ("l3", None), ("banana", None), ("", None),
    (None, None), (3, None), (True, None)])
def test_a_value_that_is_not_a_label_was_cut_into_one(value, label):
    """`_level_label`'s docstring says a value that is not one of the five labels gives None. The first build
    also cut at the first underscore, so the NAME "L3_REDUCED" came out as the label "L3" while the docstring
    said None (the review's mutant M23 survived: nothing passed such a value). The real callers pass a `Level`,
    whose value is the label; any other text is unknown."""
    assert app_mod._level_label(value) == label


# ------------------------------------------------------------------ record only
def _string_constants(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value, node.lineno
        elif isinstance(node, ast.JoinedStr):
            yield "".join(p.value for p in node.values
                          if isinstance(p, ast.Constant) and isinstance(p.value, str)), node.lineno


_SELECT_FROM_SIGNAL_READING = re.compile(
    r"\bselect\b(?P<columns>.*?)\bfrom\s+signal_reading\b(?!_)", re.I | re.S)


def _level_column_readers(source: str, where: str, *, owns_the_table: bool = False) -> list[str]:
    """What in ``source`` reads `signal_reading.capability_level`, or could.

    Three shapes: a SELECT over the table that names the column anywhere in the statement (a WHERE counts);
    a `SELECT *` (or `SELECT signal_reading.*`) over it, because a star hands the column to whatever reads the
    row; and, in the module that owns the table, a read of the column off a fetched row (`row["capability_level"]`
    or `row.capability_level`). Adjacent string literals are one constant in the syntax tree, so a query split over
    several lines is seen whole; a query built at run time is not (a tripwire, not a proof)."""
    tree = ast.parse(source)
    found = []
    for value, lineno in _string_constants(tree):
        for match in _SELECT_FROM_SIGNAL_READING.finditer(value):
            if "capability_level" in value:
                found.append(f"{where}:{lineno}: a query over signal_reading names capability_level")
            elif re.fullmatch(r"\s*(?:[a-z_]+\.)?\*\s*", match.group("columns"), re.I):
                found.append(f"{where}:{lineno}: SELECT * over signal_reading")
    if owns_the_table:
        for node in ast.walk(tree):
            if (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
                    and node.slice.value == "capability_level"):
                found.append(f"{where}:{node.lineno}: a row is read by the key capability_level")
            if isinstance(node, ast.Attribute) and node.attr == "capability_level":
                found.append(f"{where}:{node.lineno}: a row is read by the attribute capability_level")
    return found


def test_a_reader_of_the_level_column_appeared_without_a_review():
    """The column is record only. If a module starts selecting `signal_reading.capability_level`, or the
    graded row grows a `capability_level` field, that reader must say what it does with the NULL rows of
    before 25 Nov 2026 ("unknown", never "L3") and this test is changed with it, in the same commit. Scans
    `src` and `scripts`; `storage/signal_reading.py` is also checked for a read off a fetched row."""
    assert "capability_level" not in ReadingRow.__dataclass_fields__
    offenders = []
    for base in ("src", "scripts"):
        for path in sorted((ROOT / base).rglob("*.py")):
            text = path.read_text()
            if "signal_reading" not in text:
                continue
            owns = path == ROOT / "src/tbot/storage/signal_reading.py"
            offenders += _level_column_readers(text, str(path.relative_to(ROOT)), owns_the_table=owns)
    assert not offenders, f"something reads signal_reading.capability_level: {offenders}"


def test_the_level_column_tripwire_missed_a_select_star():
    """The review's mutant M33: `due_readings` changed to `SELECT *` and a read of `r["capability_level"]`.
    The first tripwire looked for a SELECT that NAMES the column, so all three files stayed green. The scanner
    itself is tested here on planted sources: each of these is a reader, and the clean ones are not."""
    star = ('def due_readings(conn, now):\n'
            '    rows = conn.execute("SELECT * FROM signal_reading WHERE resolved = 0").fetchall()\n'
            '    return [r["capability_level"] for r in rows]\n')
    assert len(_level_column_readers(star, "m.py", owns_the_table=True)) == 2
    assert _level_column_readers(
        'x = ("SELECT id, tag "\n     "  FROM signal_reading "\n     " WHERE capability_level = ?")', "m.py")
    assert _level_column_readers('x = "SELECT signal_reading.* FROM signal_reading"', "m.py")
    assert _level_column_readers('row.capability_level', "m.py", owns_the_table=True)
    clean = ('def due_readings(conn, now):\n'
             '    return conn.execute("SELECT id, cycle_at, tag FROM signal_reading WHERE resolved = 0").fetchall()\n')
    assert _level_column_readers(clean, "m.py", owns_the_table=True) == []
    assert _level_column_readers('x = "SELECT * FROM signal_reading_hold"', "m.py") == []
    assert _level_column_readers('x = "SELECT capability_level FROM decision"', "m.py") == []
