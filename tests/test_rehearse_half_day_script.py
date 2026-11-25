"""``scripts/rehearse_half_day.py``: the rehearsal of a 13:00 early close (Fri 27 Nov 2026 and Thu 24 Dec 2026).

Plan row 18 (box #97; box #90, the drive's own reading, stays open), brief ``docs/audit/research/friday-half-day-2026-11-27-rehearsal-2026-11-24.md``. The tool asks
every reader that decides on the close what it says at each clock (``check``), and builds the REAL ``Engine.tick`` on a synthetic
half day with a fake clock and the in-process simulator (``run``). Every expected value is computed from ``session_for(date).close``;
the golden table of 27 Nov is typed HERE, so that a change of a rule is a visible edit of the test as well as of the code.

Every test is named after the mistake it guards, and was mutation proven (a reader put back to a 16:00 close, an engine that reads one,
a stage with a wrong expectation, a reader that raises, an order site, a write outside ``--out``).
"""
from __future__ import annotations

import ast
import contextlib
import dataclasses
import datetime as dt
import importlib.util
import io
import json
import logging
import os
import pathlib
import socket
import subprocess
import sys

import pytest

from tbot.config import DEFAULTS
from tbot.market_calendar import ET, session_for

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "rehearse_half_day.py"
PKG = ROOT / "scripts" / "rehearsal"
WORLD = PKG / "half_day_world.py"
MODULES = [SCRIPT, WORLD]

HALF = dt.date(2026, 11, 27)
XMAS_EVE = dt.date(2026, 12, 24)

CLOCKS = ["12:28", "12:28:59", "12:29", "12:38:59", "12:39", "12:40", "12:49:59", "12:50", "12:59", "13:00", "13:05", "16:00", "16:30"]
"""The default ten clocks and the three edges (``--edges``), in time order."""


def row(*pairs: tuple[str, int]) -> list[str]:
    """``row(("HOLD", 5), ("SESSION_END", 4), ("CLOSED", 4))`` is a golden row of 13 cells."""
    out: list[str] = []
    for code, n in pairs:
        out += [code] * n
    assert len(out) == len(CLOCKS), out
    return out


GOLDEN_STAGES = {
    # a macd_rsi candidate: the engine's whole-tick gate (the tier holds the order, so a pass is ALLOWED and 0 orders)
    "S2": row(("ALLOWED", 4), ("WINDOW", 5), ("CLOSED", 4)),
    # a long_term candidate: one order to 12:28:59, the buffer note from 12:29:00, the window note from 12:39:00
    "S3": row(("ENTER", 2), ("BUFFER", 2), ("WINDOW", 5), ("CLOSED", 4)),
    # a long_term lot at its price paid: held to 12:39:59, the same-day sale from 12:40:00
    "S4": row(("HOLD", 5), ("SESSION_END", 4), ("CLOSED", 4)),
    # the same lot through the 15% stop: its own label all the way, never session_end
    "S5": row(("STOP", 9), ("CLOSED", 4)),
    # an armed profit floor: the floor's label before the window, the same-day sale (rung 6 beats 7a) from 12:40:00
    "S6": row(("PROFIT_FLOOR", 5), ("SESSION_END", 4), ("CLOSED", 4)),
    # a floor sale at 12:20, then a candidate in another contract: the pause to 12:29, then the buffer, then the window
    "S7": row(("PAUSE", 2), ("BUFFER", 2), ("WINDOW", 5), ("CLOSED", 4)),
    # the pause's own reading, in trading minutes: held to 12:35:00 (the buffer note hides it from 12:29)
    "S7p": row(("ACTIVE", 3), ("EXPIRED", 10)),
    # the once-a-day passes (the tuner, shadow auto-promotion, the drive's earn-back readiness): nothing before 13:00:00, the whole pass from it;
    # a fresh data folder for each clock, so each clock is the day's first pass. The big moves record covers the day from its close.
    "S15t": row(("NOT_RUN", 9), ("RAN", 4)),
    "S15a": row(("NOT_RUN", 9), ("RAN", 4)),
    "S15e": row(("NOT_RUN", 9), ("RAN", 4)),
    "S15b": row(("NOT_COVERED", 9), ("COVERED", 4)),
}
GOLDEN_STAGES_WHEN_PRESENT = {
    # tonight's two branches, when this build has them (the keys are NOT in DEFAULTS before they merge)
    "S8": row(("STOP_PAUSE", 2), ("BUFFER", 2), ("WINDOW", 5), ("CLOSED", 4)),
    "S8d": row(("STOP_DAY", 2), ("BUFFER", 2), ("WINDOW", 5), ("CLOSED", 4)),
    "S9": row(("HOLD", 7), ("SESSION_END_STALE", 2), ("CLOSED", 4)),
}

GOLDEN_READERS = {
    # (bool readers say yes/no; the close itself, 13:00:00, still counts as inside the three closed-interval readers)
    "R1": row(("no", 4), ("yes", 6), ("no", 3)),       # too_late_to_open: 12:39:00 to 13:00:00
    "R2": row(("no", 2), ("yes", 8), ("no", 3)),       # the long_term entry cutoff: 12:29:00 to 13:00:00
    "R3": row(("no", 5), ("yes", 5), ("no", 3)),       # the same-day sale is due: 12:40:00 to 13:00:00
    "R4": row(("yes", 9), ("no", 4)),                  # the exchange is in session: [09:30, 13:00)
    "R5": row(("yes", 9), ("no", 4)),                  # the watch reads the exchange as open
    "R6": row(("yes", 10), ("no", 3)),                 # the market lane: to 13:05
    "R7": row(("session", 9), ("post", 4)),            # the recorded session phase
    "R8": row(("yes", 10), ("no", 3)),                 # the bar one minute before the clock is regular session
    "R9": row(("yes", 10), ("no", 3)),                 # the end-of-day review is refused until 13:05
    "R10": row(("no", 10), ("yes", 3)),                # the post-mortem treats the session as over from 13:05
    "R11": row(("none", 9), ("2026-11-27", 4)),        # big moves: 27 Nov is a closed session from 13:00:00
    "R12": row(("runs", 11), ("stopped", 2)),          # the MACD/RSI watcher: to 13:10
    "R13": row(("yes", 9), ("no", 2), ("yes", 2)),     # the chain read: every minute, then every 900 s from 12:59:08
    "R15": row(("13:30", 13)),
}

CLOSED_DAY_CLOCKS = ["09:31", "12:00", "12:40", "15:45", "16:30"]


# ----------------------------------------------------------------------------- loading the tool
def load_script(name: str = "rehearse_half_day_under_test"):
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module           # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def rh():
    return load_script()


def cache_file(tmp_path: pathlib.Path, rows: dict | None = None) -> pathlib.Path:
    path = tmp_path / "config_cache.json"
    path.write_text(json.dumps({"long_term_stop_fraction": 0.15} if rows is None else rows))
    return path


def go(rh, tmp_path, *argv, rows: dict | None = None, out: str = "out", cache: pathlib.Path | None = None):
    """Run the tool's ``main`` in-process and return ``(exit code, stdout, stderr)``."""
    out_dir = tmp_path / out
    cache = cache if cache is not None else cache_file(tmp_path, rows)
    command, *rest = argv
    extra = ["--config-cache", str(cache)]
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        try:
            code = rh.main([command, *rest, *extra, "--out", str(out_dir)])
        except SystemExit as exc:
            code = exc.code
    return code, stdout.getvalue(), stderr.getvalue()


@pytest.fixture(scope="module")
def golden(rh, tmp_path_factory):
    """One full run on 27 Nov with the edges (about four seconds), shared by the tests that read its rows."""
    tmp = tmp_path_factory.mktemp("golden")
    code, out, err = go(rh, tmp, "run", "--date", "2026-11-27", "--edges", "--json", "run.json")
    return types_namespace(code=code, out=out, err=err, doc=json.loads((tmp / "out" / "run.json").read_text()), tmp=tmp)


def types_namespace(**kw):
    import types

    return types.SimpleNamespace(**kw)


def cells(doc: dict, section: str, key: str) -> dict[str, list[str]]:
    """``{id: [actual per clock in time order]}`` from a result document."""
    out: dict[str, list[str]] = {}
    for r in doc[section]:
        out.setdefault(r[key], []).append(r["actual"])
    return out


# ============================================================================== the golden table
def test_the_half_day_golden_table_moved(golden):
    """The engine's decisions at every clock of Fri 27 Nov, typed above. Any rule that changes what the real ``Engine.tick`` does on
    a 13:00 close moves a cell and fails here: the test, not the operator on Friday, finds it."""
    assert golden.code == 0, golden.out[-3000:] + golden.err[-1500:]
    got = cells(golden.doc, "stages", "stage")
    absent = "long_term_max_stops_per_day" not in DEFAULTS
    for stage, want in GOLDEN_STAGES.items():
        assert got[stage] == want, (stage, dict(zip(CLOCKS, got[stage], strict=True)))
    for stage, want in GOLDEN_STAGES_WHEN_PRESENT.items():
        has = ("long_term_session_end_stale_ok" in DEFAULTS) if stage == "S9" else not absent
        assert got[stage] == (want if has else row(("ABSENT", 13))), (stage, got[stage])


def test_the_half_day_readers_golden_table_moved(golden):
    """The pure readers at every clock. At exactly 13:00:00 the three closed-interval readers (too late to open, the long-term
    cutoff, the same-day sale due) still say yes: their bound is inclusive, and the engine returns before them from the close."""
    got = cells(golden.doc, "readers", "id")
    for rid, want in GOLDEN_READERS.items():
        assert got[rid] == want, (rid, dict(zip(CLOCKS, got[rid], strict=True)))
    assert golden.doc["clocks"] == CLOCKS


def test_the_fixed_clocks_were_called_the_calendar(golden):
    """Three clocks are not the calendar's close alone: the archive's daily set (fixed 16:30), the rule loop's start (fixed 16:20) and
    the sidecar's review, due the close plus a delay read from the sidecar's source (13:15; the sidecar is never imported by this tool
    because the model layer is imported only by the modules the boundary test names)."""
    got = {r["id"]: r["actual"] for r in golden.doc["fixed_clocks"]}
    assert got == {"F1": "16:30", "F2": "16:20", "F3": "13:15 (close + 15 min)"}, got


def test_the_half_day_rehearsal_imported_the_model_layer():
    """The model layer (``tbot.llm``, ``tbot.agents``) is imported only by the modules ``tests/test_model_layer_import_boundary.py``
    names. The first build imported ``tbot.llm.shadow`` for one constant and that guard failed."""
    for path in MODULES:
        for name in _imported_modules(_tree(path)):
            assert not (name == "tbot.llm" or name.startswith("tbot.llm.") or name == "tbot.agents" or name.startswith("tbot.agents.")), (
                f"{path.name} imports {name}")


def test_the_closed_day_next_door_acted(golden):
    """Thu 26 Nov: the real engine, a held lot and a long_term candidate, five clocks. Nothing is read, decided or sent."""
    assert [r["clock"] for r in golden.doc["thursday"]] == CLOSED_DAY_CLOCKS
    assert all(r["actual"] == "CLOSED" and r["ok"] for r in golden.doc["thursday"]), golden.doc["thursday"]


def test_every_row_of_the_golden_run_matched_its_expectation(golden):
    assert golden.doc["failures"] == [], golden.doc["failures"]
    assert "PASS: 0 row(s) differ" in golden.out


def test_the_known_lab_defect_was_called_fixed_or_hidden(golden):
    """D1 is NOT fixed by this tool: the Lab's three K1230 books open at 12:30 and are flattened at 12:40, a ten-minute trade labelled
    one hour. The run PRINTS them (and does not fail), and ``--strict`` makes them a failure. K0946_call_hold3h loses six of its 180
    minutes and is only trimmed."""
    assert golden.doc["known_defects"] == ["K1230_call", "K1230_call_dte1_7", "K1230_call_dte22_45"]
    by_book = {r["book"]: r for r in golden.doc["lab"]}
    for book in golden.doc["known_defects"]:
        assert by_book[book]["window"] == "12:30" and by_book[book]["possible_min"] == 10.0 and by_book[book]["declared_min"] == 60.0
    assert by_book["K0946_call_hold3h"]["trimmed"] and not by_book["K0946_call_hold3h"]["cut"]
    assert by_book["K0946_call_hold3h"]["possible_min"] == 174.0
    assert "KNOWN D1" in golden.out


def test_a_known_unfixed_defect_failed_the_default_run_or_passed_the_strict_one(rh, tmp_path):
    code, out, _ = go(rh, tmp_path, "check", "--date", "2026-11-27", "--times", "12:28,13:05")
    assert code == 0, out[-1500:]
    code, out, _ = go(rh, tmp_path, "check", "--date", "2026-11-27", "--times", "12:28,13:05", "--strict", out="strict")
    assert code == 1 and "FAIL" in out, out[-1500:]


# ============================================================================== the verdict says what was not rehearsed
STOP_AND_CLOSE_STAGES = ("S8", "S8d", "S9")


def verdict_line(out: str) -> str:
    """The line the run's verdict is on: the one that starts ``PASS:`` or ``FAIL:`` (a log summary follows it)."""
    lines = [ln for ln in out.splitlines() if ln.startswith(("PASS:", "FAIL:"))]
    assert len(lines) == 1, lines
    return lines[0]


def stages_absent(monkeypatch, *ids: str) -> None:
    """The world's stage table with the three stages of tonight's two branches CONTROLLED: those named in ``ids`` read ``ABSENT`` on both
    sides (as on a build that lacks the feature), the others are left out. So the test holds on a build that has the branches and on
    one that has not."""
    from rehearsal import half_day_world as w

    def run(_world, _now):
        return w.Cell("ABSENT", "this build lacks the feature")

    table = []
    for s in w.STAGES:
        if s.id in STOP_AND_CLOSE_STAGES:
            if s.id in ids:
                table.append(dataclasses.replace(s, run=run, expect=lambda _w, _n: "ABSENT"))
            continue
        table.append(s)
    monkeypatch.setattr(w, "STAGES", tuple(table))


def test_the_verdict_hid_the_stages_that_were_not_rehearsed(rh, tmp_path, monkeypatch):
    """A build without the close-sale branch has no S9 to show, and its run read PASS with exit 0: the Friday case it cannot show (a
    lot due for sale at 12:40 with no fresh printed bid, held to the bell and over the three-day weekend) was in no line. The
    verdict line now says how many cells were ABSENT and which stages: 2 stages x 2 clocks = 4 cells."""
    stages_absent(monkeypatch, "S8", "S9")
    code, out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28,12:40", "--no-closed-day", "--json", "r.json")
    assert code == 0, out[-1500:] + err
    line = verdict_line(out)
    assert line == ("PASS: 0 row(s) differ from the calendar's expectation; 3 known defect row(s); "
                    "4 stage cell(s) ABSENT, not rehearsed: S8, S9"), line
    doc = json.loads((tmp_path / "out" / "r.json").read_text())
    assert doc["absent_stages"] == ["S8", "S9"] and doc["absent_cells"] == 4, (doc["absent_stages"], doc["absent_cells"])


def test_a_run_that_required_its_stages_passed_with_one_absent(rh, tmp_path, monkeypatch):
    """``--require-stages`` (on ``run``; ``--strict`` is for the known defects and is unchanged) turns an ABSENT stage into a failure:
    exit 1, ``FAIL:``, and the stage is named in the verdict line."""
    stages_absent(monkeypatch, "S9")
    code, out, _ = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28", "--no-closed-day", "--require-stages")
    assert code == 1, out[-1500:]
    line = verdict_line(out)
    assert line.startswith("FAIL: 0 row(s) differ from the calendar's expectation;") and "1 stage cell(s) ABSENT, not rehearsed: S9" in line
    assert "--require-stages" in line, line


def test_a_run_that_required_its_stages_failed_with_none_absent(rh, tmp_path, monkeypatch):
    """The other way: with every stage present the same flag changes nothing (exit 0, ``PASS:``, no ABSENT clause). The three
    stages that are ABSENT on a build without tonight's branches are taken out of the table, so this holds on any build."""
    stages_absent(monkeypatch)
    code, out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28,12:40", "--no-closed-day", "--require-stages")
    assert code == 0, out[-1500:] + err
    line = verdict_line(out)
    assert line.startswith("PASS: ") and "ABSENT" not in line, line


def test_the_strict_flag_failed_on_an_absent_stage_or_the_required_flag_on_a_defect(rh, tmp_path, monkeypatch):
    """The two flags are two questions. ``--strict``: a known unfixed defect (D1) fails. ``--require-stages``: a stage that was not
    rehearsed fails. Neither answers the other's question."""
    stages_absent(monkeypatch, "S9")
    code, out, _ = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28", "--no-closed-day", "--strict")
    assert code == 1 and "FAIL" in verdict_line(out) and "3 known defect row(s)" in verdict_line(out), out[-1200:]
    code, out, _ = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28", "--no-closed-day", "--require-stages", out="again")
    assert code == 1 and "ABSENT, not rehearsed: S9" in verdict_line(out), "a defect is not what failed this run"
    stages_absent(monkeypatch)
    code, out, _ = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28", "--no-closed-day", "--require-stages", out="third")
    assert code == 0 and "3 known defect row(s)" in verdict_line(out), "--require-stages failed a run on a known defect"


def test_check_accepted_a_flag_about_stages_it_does_not_run(rh, tmp_path):
    """``check`` builds no engine and has no stage, so a flag about stages is a usage error there, not a flag that is accepted and
    ignored."""
    code, _out, err = go(rh, tmp_path, "check", "--date", "2026-11-27", "--require-stages")
    assert code == 2 and "require-stages" in err, err


# ============================================================================== a closed day, and the calendar rows, can fail the run
THURSDAY = dt.date(2026, 11, 26)


def thursday_is_a_session(real):
    """``session_for`` as an engine would see it if the exchange were open on Thanksgiving: Wednesday's session moved one day on."""
    def fake(day):
        if day == THURSDAY:
            wed = real(dt.date(2026, 11, 25))
            one_day = dt.timedelta(days=1)
            return dataclasses.replace(wed, date=THURSDAY, open=wed.open + one_day, close=wed.close + one_day)
        return real(day)
    return fake


def test_the_engine_acted_on_a_closed_day_and_the_run_passed(rh, tmp_path, monkeypatch):
    """S17 asserts that on the closed day next door the engine reads nothing, decides nothing and sends nothing. If the engine's
    calendar says the exchange is open on Thu 26 Nov (a 09:30 to 16:00 session), the held lot is looked at and the stage says ACTED at
    the four clocks inside it (09:31, 12:00, 12:40, 15:45; 16:30 is after that session's close and still reads CLOSED): the run FAILS
    (exit 1), and the four rows are named. The first build dropped the closed-day rows from the failures and a test could not tell,
    and no test could make the engine act on a closed day (the code ACTED was never reached)."""
    import tbot.engine as engine_mod

    monkeypatch.setattr(engine_mod, "session_for", thursday_is_a_session(engine_mod.session_for))
    code, out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28", "--json", "r.json")
    assert code == 1, out[-2500:] + err
    assert out.count("DIFFERS S17 ") == 4, out[-2500:]
    doc = json.loads((tmp_path / "out" / "r.json").read_text())
    assert [r["actual"] for r in doc["thursday"]] == ["ACTED"] * 4 + ["CLOSED"], doc["thursday"]
    assert all("market_open=True" in r["text"] for r in doc["thursday"][:4]), doc["thursday"]
    assert len([f for f in doc["failures"] if f.startswith("S17")]) == 4, doc["failures"]


def test_the_closed_day_stage_never_said_acted(tmp_path, monkeypatch):
    """The stage's other half, called alone: an engine that is open on a day the tool calls closed is ACTED, and one that is shut is CLOSED."""
    from rehearsal import half_day_world as w

    import tbot.engine as engine_mod

    world = w.make_world(THURSDAY, cache_file(tmp_path), tmp_path / "scratch")
    now = w.at(THURSDAY, 12, 0)
    assert w.stage_thursday(world, now).code == "CLOSED"
    monkeypatch.setattr(engine_mod, "session_for", thursday_is_a_session(engine_mod.session_for))
    cell = w.stage_thursday(world, now)
    assert cell.code == "ACTED" and "market_open=True" in cell.text, cell


def test_a_calendar_row_that_differed_passed_the_run(rh, tmp_path, monkeypatch):
    """S1: the day's session seconds are read from the calendar by a second function and compared with the close minus the open. When
    they disagree the row is named and the run fails. (The other S1 rows compare the calendar with itself, or with a refusal that
    ``execute`` already made, so this is the only independent S1 reading; the first build dropped the S1 rows from the failures and no
    test noticed.)"""
    monkeypatch.setattr(rh, "regular_session_seconds", lambda _day: 23400.0)
    code, out, err = go(rh, tmp_path, "check", "--date", "2026-11-27", "--times", "12:28")
    assert code == 1, out[-1500:] + err
    assert "DIFFERS S1 session seconds" in out and "got '23400'" in out and "expected '12600'" in out, out[-1500:]


# ============================================================================== the settings cache is judged, not skipped
def test_a_truncated_settings_cache_ran_on_the_shipped_defaults_and_passed(rh, tmp_path):
    """A cache file cut in the middle (a copy that did not finish) read as no overlay at all: the run was the SHIPPED DEFAULTS, said by
    one WARNING, with exit 0 and PASS. It is exit 3 now, in both commands, and names the file."""
    cut = tmp_path / "cut.json"
    cut.write_text('{"long_term_stop_fraction": 0.15, "long_term_prof')
    for command in ("check", "run"):
        code, out, err = go(rh, tmp_path, command, "--date", "2026-11-27", "--times", "12:28", cache=cut, out=f"o-{command}")
        assert code == 3 and "cut.json" in err and "not valid JSON" in err and "Traceback" not in err, (command, err)
        assert "PASS" not in out, out[-500:]


def test_a_settings_cache_that_was_a_list_was_a_traceback_and_exit_1(rh, tmp_path):
    """Valid JSON that is not an object of settings rows crashed in the loader (a traceback, exit 1: the code of "a row differs").
    It is exit 3 with a sentence."""
    bad = tmp_path / "list.json"
    bad.write_text("[1, 2, 3]")
    for command in ("check", "run"):
        code, _out, err = go(rh, tmp_path, command, "--date", "2026-11-27", "--times", "12:28", cache=bad, out=f"o-{command}")
        assert code == 3 and "list.json" in err and "not an object" in err and "Traceback" not in err, (command, code, err)


def test_a_settings_cache_with_no_accepted_row_ran_the_shipped_defaults(rh, tmp_path):
    """A cache whose every row was refused (or an empty object) is not the live configuration: for ``run`` it is exit 3, and the
    sentence says how many rows were in the file. ``check`` stays lenient about a file with no row (the shipped defaults, said)."""
    only_bad = tmp_path / "only-bad.json"
    only_bad.write_text(json.dumps({"max_trades_per_day": "many"}))
    code, _out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28", cache=only_bad)
    assert code == 3 and "1 row(s)" in err and "none was accepted" in err, err
    empty = tmp_path / "empty-object.json"
    empty.write_text("{}")
    code, _out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28", cache=empty, out="o2")
    assert code == 3 and "holds no row" in err, err
    code, out, err = go(rh, tmp_path, "check", "--date", "2026-11-27", "--times", "12:28", cache=empty, out="o3")
    assert code == 0 and "Traceback" not in err, out[-800:] + err


def test_a_refused_settings_row_was_not_said(rh, tmp_path):
    """One row of the cache is refused by the loader (the bot refuses it the same way and runs the rest). The old tool dropped the
    complaint: nothing in its output said that one setting of the rehearsal was the shipped default. The line, the refused row, the
    count in the verdict line and the JSON now say it; the run is not a failure (the bot's own behaviour)."""
    mixed = tmp_path / "mixed.json"
    mixed.write_text(json.dumps({"long_term_stop_fraction": 0.15, "max_trades_per_day": "many"}))
    code, out, err = go(rh, tmp_path, "check", "--date", "2026-11-27", "--times", "12:28", "--json", "r.json", cache=mixed)
    assert code == 0, out[-1500:] + err
    assert "Settings cache copy: 2 row(s) in the file, 1 accepted, 1 refused" in out, out[:800]
    assert "refused: max_trades_per_day: expected a number" in out
    assert "1 settings row(s) refused" in verdict_line(out), verdict_line(out)
    doc = json.loads((tmp_path / "out" / "r.json").read_text())
    assert doc["settings"]["file_rows"] == 2 and doc["settings"]["accepted"] == 1 and len(doc["settings"]["complaints"]) == 1, doc["settings"]


def test_a_clean_settings_cache_said_nothing_about_itself(rh, tmp_path):
    """The control of the test above: no refused row, no clause in the verdict line, the line still says what was read."""
    code, out, _ = go(rh, tmp_path, "check", "--date", "2026-11-27", "--times", "12:28", rows={"long_term_stop_fraction": 0.15})
    assert code == 0 and "Settings cache copy: 1 row(s) in the file, 1 accepted, 0 refused" in out
    assert "settings row(s) refused" not in verdict_line(out)


# ============================================================================== the orders are counted, not assumed
def test_the_orders_the_scenes_sent_were_not_counted(golden):
    """The only orders are the in-process simulator's. Each stage cell counts the orders its scene handed to it, and the run prints
    the total: a number the subprocess test below checks against the table, so "no order was sent to a venue" is a count and not a
    sentence. S2 is a shadow strategy's candidate (the tier holds the order): never an order. S3 sends one at ENTER; S4 one at SESSION_END;
    S5 one at STOP; S6 one at the floor's sale or the same-day sale; a held lot and a closed market send none."""
    doc = golden.doc
    by_stage: dict[str, list[dict]] = {}
    for r in doc["stages"]:
        by_stage.setdefault(r["stage"], []).append(r)
    assert all(r["orders"] == 0 for r in by_stage["S2"]), [r["orders"] for r in by_stage["S2"]]
    sells = {"S3": {"ENTER"}, "S4": {"SESSION_END"}, "S5": {"STOP"}, "S6": {"PROFIT_FLOOR", "SESSION_END"}}
    for stage, codes in sells.items():
        got = [(r["actual"], r["orders"]) for r in by_stage[stage]]
        assert got == [(code, 1 if code in codes else 0) for code, _n in got], (stage, got)
    assert doc["orders_sent"] == sum(r["orders"] for r in doc["stages"] + doc["thursday"]) > 0
    assert f"Orders handed to the in-process simulator: {doc['orders_sent']} " in golden.out


# ============================================================================== a reader that keeps a 16:00 close
def sixteen_hundred(real):
    """``session_for`` as a reader that kept a 16:00 close would see it for the half day only."""
    def fake(day):
        s = real(day)
        if s is not None and day == HALF:
            return dataclasses.replace(s, close=s.close.replace(hour=16))
        return s
    return fake


READERS_WITH_THEIR_OWN_CALENDAR = [
    ("tbot.risk.exits", "R1"),
    ("tbot.paper_trading.risk.long_term_exits", "R2"),
    ("tbot.paper_trading.risk.long_term_exits", "R3"),
    ("tbot.app", "R4"),
    ("tbot.app", "R5"),
    ("tbot.data.market_lane", "R6"),
    ("tbot.data.bars", "R8"),         # reads the calendar through the cached ``_regular_bounds`` (see below)
    ("tbot.research.eod_review", "R9"),
    ("tbot.storage.postmortem", "R10"),
    ("tbot.research.big_moves", "R11"),
    ("tbot.shadow_learning.research.macd_rsi_watcher", "R12"),
    ("tbot.research.rule_review", "R15"),
]


@pytest.mark.parametrize("module,reader", READERS_WITH_THEIR_OWN_CALENDAR)
def test_the_half_day_rehearsal_read_a_1600_close(rh, tmp_path, monkeypatch, module, reader):
    """A reader that keeps a 16:00 close is named and fails the run (exit 1). The expectation is computed from the TOOL's own
    calendar reading, so the mistake is one reader's, not the tool's: the patch changes ONE module's ``session_for`` only."""
    import importlib

    mod = importlib.import_module(module)
    if module == "tbot.data.bars":
        # the bar reads its day's bounds through one cached function; put a 16:00 close into THAT (the original, uncached body
        # is called through ``__wrapped__``, so the real cache is never filled with the mutant's answer)
        real_bounds = mod._regular_bounds.__wrapped__

        def bounds(day):
            got = real_bounds(day)
            return got if got is None or day != HALF else (got[0], got[1].replace(hour=16))

        mod._regular_bounds.cache_clear()
        monkeypatch.setattr(mod, "_regular_bounds", bounds)
    else:
        assert hasattr(mod, "session_for"), f"{module} no longer reads the calendar by that name; update this table"
        monkeypatch.setattr(mod, "session_for", sixteen_hundred(mod.session_for))
    code, out, _ = go(rh, tmp_path, "check", "--date", "2026-11-27", "--edges")
    assert code == 1, out[-2500:]
    assert f"DIFFERS {reader} " in out, out[-2500:]


def test_the_engine_read_a_1600_close(rh, tmp_path, monkeypatch):
    """The same mistake in the ENGINE: its calendar says 16:00 for 27 Nov, so the window never opens at 12:39 and the lot is never sold
    at 12:40. The stages say so, by name, and the run fails."""
    import tbot.engine as engine_mod

    monkeypatch.setattr(engine_mod, "session_for", sixteen_hundred(engine_mod.session_for))
    code, out, _ = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28,12:40,12:59,13:05", "--no-closed-day")
    assert code == 1, out[-3000:]
    for stage in ("S2", "S3", "S4"):
        assert f"DIFFERS {stage} " in out, (stage, out[-3000:])


# ============================================================================== usage, dates and the settings cache
def test_a_non_early_close_date_was_rehearsed_as_a_half_day(rh, tmp_path):
    for command in ("check", "run"):
        code, _out, err = go(rh, tmp_path, command, "--date", "2026-11-25")
        assert code == 3, (command, err)
        assert "16:00" in err and "not early" in err, err


def test_a_closed_day_was_rehearsed_as_a_half_day(rh, tmp_path):
    code, _out, err = go(rh, tmp_path, "check", "--date", "2026-11-26")
    assert code == 3 and "not a trading day" in err, err
    code, _out, err = go(rh, tmp_path, "check", "--date", "2026-11-28")
    assert code == 3, err


def test_the_other_half_day_of_2026_was_refused_or_read_with_the_wrong_close(rh, tmp_path):
    """Thu 24 Dec 2026 is the second 13:00 close: every expectation is computed from its own calendar, so the tool works there too,
    and its contract is not already expired on the day (the held contract is 21 days out from the day under rehearsal)."""
    assert session_for(XMAS_EVE).is_early_close
    code, out, err = go(rh, tmp_path, "run", "--date", "2026-12-24", "--times", "12:28,12:40,13:05", "--no-closed-day")
    assert code == 0, out[-3000:] + err[-1500:]
    assert "Half-day rehearsal Thu 24 Dec 2026" in out
    doc_rows = {s: [c for c in out.splitlines() if c.strip().startswith(s + " ")] for s in ("S3", "S4")}
    assert "ENTER" in doc_rows["S3"][0] and "SESSION_END" in doc_rows["S4"][0], doc_rows


def test_a_missing_settings_cache_ran_the_defaults_and_said_nothing(rh, tmp_path, capsys):
    code, _out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", cache=tmp_path / "no-such-cache.json")
    assert code == 3 and "no-such-cache.json" in err, err
    empty = tmp_path / "empty.json"
    empty.write_text("")
    code, _out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", cache=empty, out="out2")
    assert code == 3 and "empty.json" in err, err


def test_check_with_no_settings_cache_ran_the_run_mode_default(rh, tmp_path):
    """``check`` builds no engine of its own, so a missing cache is the shipped defaults (an empty copy in ``--out``); ``run`` refuses it
    (the test above). The copy is made either way, so everything reads one file in ``--out``."""
    code, out, err = go(rh, tmp_path, "check", "--date", "2026-11-27", "--times", "12:28,13:05", cache=tmp_path / "none.json")
    assert code == 0 and "Traceback" not in err, out[-1500:] + err
    assert (tmp_path / "out" / "config_cache.copy.json").read_text() == "{}"


def test_a_halt_latch_left_by_an_earlier_run_halted_this_one(tmp_path):
    """The engine's halt latches live in a scratch folder under ``--out``. A run into the SAME ``--out`` as an earlier one would have
    read the earlier run's latch files; every scene's folder is emptied of plain files first (and nothing else is touched)."""
    from rehearsal import half_day_world as w

    world = w.make_world(HALF, cache_file(tmp_path), tmp_path / "scratch")
    folder = tmp_path / "scratch" / "s3"
    folder.mkdir(parents=True)
    (folder / "drawdown_halt.json").write_text("stale latch of an earlier run")
    (folder / "streak_halt.json").write_text("stale")
    (folder / "nested").mkdir()
    (folder / "nested" / "keep.txt").write_text("keep")
    sibling = tmp_path / "scratch" / "other"
    sibling.mkdir()
    (sibling / "keep.json").write_text("keep")
    w.build_engine(world, w.at(HALF, 12, 28), lot=False, strategy=None, scratch_name="s3")
    assert not (folder / "drawdown_halt.json").exists() and not (folder / "streak_halt.json").exists()
    assert (folder / "nested" / "keep.txt").read_text() == "keep" and (sibling / "keep.json").read_text() == "keep"


def test_the_watcher_check_wrote_outside_out(rh, tmp_path, monkeypatch):
    """Reader R12 builds a real watcher, which makes a log folder: it is made INSIDE ``--out``, not in the system's temp folder."""
    import tempfile

    seen = []
    real = tempfile.TemporaryDirectory

    def spy(*args, **kwargs):
        seen.append(kwargs.get("dir"))
        return real(*args, **kwargs)

    monkeypatch.setattr(tempfile, "TemporaryDirectory", spy)
    code, _out, err = go(rh, tmp_path, "check", "--times", "12:28,13:05")
    assert code == 0, err
    assert seen and all(d is not None and (tmp_path / "out").resolve() in pathlib.Path(d).resolve().parents for d in seen), seen


def test_the_settings_cache_was_changed_by_the_run(rh, tmp_path):
    """The cache is COPIED into ``--out`` and read there; the original is byte-identical afterwards."""
    cache = cache_file(tmp_path, {"long_term_stop_fraction": 0.15, "long_term_profit_floor_enabled": True})
    before = cache.read_bytes()
    stat_before = (cache.stat().st_mtime_ns, cache.stat().st_size)
    code, _out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28,13:05", "--no-closed-day", cache=cache)
    assert code == 0, err
    assert cache.read_bytes() == before and (cache.stat().st_mtime_ns, cache.stat().st_size) == stat_before
    assert (tmp_path / "out" / "config_cache.copy.json").read_bytes() == before


def test_the_rehearsal_wrote_into_the_repository_or_the_live_data_dir(rh, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    assert rh.check_out_dir(tmp_path / "elsewhere", data_dir=data) == (tmp_path / "elsewhere").resolve()
    for bad in (ROOT, ROOT / "docs" / "scratch", data, data / "parquet", data / "rehearsal"):
        with pytest.raises(ValueError):
            rh.check_out_dir(bad, data_dir=data)


@pytest.mark.parametrize("command", ["check", "run"])
def test_the_command_line_wrote_into_the_repository_or_the_live_data_dir(rh, tmp_path, command, capsys):
    """The guard is worth something only if the command line CALLS it: ``--out`` inside the checkout or the data directory is a usage
    error (exit 2), through ``parse_args`` and through ``main``, and nothing is created there."""
    data = tmp_path / "data"
    data.mkdir()
    for bad in (ROOT / "docs" / "never-written", ROOT, data, data / "sub"):
        with pytest.raises(SystemExit) as exc:
            rh.parse_args([command, "--out", str(bad)], data_dir=data)
        assert exc.value.code == 2
        err = capsys.readouterr().err
        assert "results never go there" in err or "live data directory" in err, err
    with pytest.raises(SystemExit) as exc:
        rh.main([command, "--out", str(ROOT / "docs" / "never-written")])
    assert exc.value.code == 2
    assert not (ROOT / "docs" / "never-written").exists()
    ns = rh.parse_args([command, "--out", str(tmp_path / "ok")], data_dir=data)
    assert ns.out == (tmp_path / "ok").resolve()


def test_the_default_out_folder_was_inside_the_repository_or_the_live_folder(rh):
    ns = rh.parse_args(["check"])
    live = pathlib.Path.home() / ".trading-bot"
    assert ROOT.resolve() not in ns.out.parents and live.resolve() not in ns.out.parents and ns.out != live.resolve()


@pytest.mark.parametrize("bad", ["25:00", "12:5", "12:60", "noon", "12:00:00:00", "12-30", ""])
def test_a_bad_clock_was_a_traceback(rh, tmp_path, bad, capsys):
    code, _out, err = go(rh, tmp_path, "check", "--times", f"12:28,{bad}" if bad else bad)
    assert code == 2 and "Traceback" not in err, err


def test_an_empty_clock_list_ran_nothing_and_passed(rh, tmp_path):
    """No clocks is not a rehearsal: a run that asked nothing must not read PASS."""
    code, out, err = go(rh, tmp_path, "check", "--times", " , ")
    assert code == 2 and "PASS" not in out and "at least one clock" in err, (out, err)


def test_the_edges_were_not_added_or_not_sorted(rh):
    ns = rh.parse_args(["check", "--times", "13:05,12:28", "--edges"])
    assert [f"{c:%H:%M:%S}" for c in ns.clocks] == ["12:28:00", "12:28:59", "12:38:59", "12:49:59", "13:05:00"]
    assert all(c.tzinfo is not None and c.utcoffset() == ET.utcoffset(c) for c in ns.clocks), "an aware Eastern clock"
    ns = rh.parse_args(["check", "--times", "12:28,12:28:59", "--edges"])
    assert len(ns.clocks) == 4, "a clock given twice is one clock"


def test_the_json_name_escaped_out(rh, tmp_path):
    for bad in ("../x.json", "a/b.json", "..", "."):
        code, _out, _err = go(rh, tmp_path, "check", "--json", bad)
        assert code == 2, bad
    code, _out, err = go(rh, tmp_path, "check", "--times", "12:28", "--json", "r.json")
    assert code == 0, err
    assert json.loads((tmp_path / "out" / "r.json").read_text())["day"] == "2026-11-27"


# ============================================================================== the tool itself must not lie
def test_a_stage_that_differed_from_its_expectation_exited_zero(rh, tmp_path, monkeypatch):
    """A stage whose engine answer differs from the calendar's expectation fails the run (exit 1) and the row is NAMED with both
    values; the table marks the cell."""
    from rehearsal import half_day_world as w

    stage = next(s for s in w.STAGES if s.id == "S4")
    wrong = dataclasses.replace(stage, run=lambda world, now: w.Cell("HOLD", "mutant: a lot never sold"))
    monkeypatch.setattr(w, "STAGES", tuple(wrong if s.id == "S4" else s for s in w.STAGES))
    code, out, _ = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28,12:50", "--no-closed-day")
    assert code == 1, out[-2000:]
    assert "DIFFERS S4 " in out and "got 'HOLD', expected 'SESSION_END'" in out
    assert "HOLD*" in out, "the cell that differs is marked in the table"
    assert "FAIL: " in out


def test_a_reader_that_raised_was_a_traceback_or_a_pass(rh, tmp_path, monkeypatch):
    """A reader that raises is a ROW (``RAISED``), and a failing one: never a traceback out of the tool and never a silent pass."""
    from tbot.data import market_lane

    def boom(_at):
        raise RuntimeError("the calendar could not answer")

    monkeypatch.setattr(market_lane.MarketLane, "in_window", staticmethod(boom))
    code, out, err = go(rh, tmp_path, "check", "--times", "12:28,13:05")
    assert code == 1 and "Traceback" not in err, err
    assert "RAISED RuntimeError" in out and "DIFFERS R6 " in out, out[-2000:]


def test_an_absent_stage_was_called_a_pass_when_the_build_has_the_feature(rh, tmp_path):
    """``ABSENT`` is for a build that lacks the feature; a build that HAS the key must run the stage (after tonight's branches merge)."""
    code, out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28", "--no-closed-day")
    assert code == 0, err
    line = {s: next(ln for ln in out.splitlines() if ln.strip().startswith(s + " ")) for s in ("S8", "S8d", "S9")}
    has_stop = "long_term_max_stops_per_day" in DEFAULTS and "long_term_pause_after_stop_min" in DEFAULTS
    assert ("ABSENT" not in line["S8"]) == has_stop and ("ABSENT" not in line["S8d"]) == has_stop, line
    has_close = "long_term_session_end_stale_ok" in DEFAULTS
    assert ("ABSENT" not in line["S9"]) == has_close, line


def test_a_second_tick_of_one_scene_read_the_chain_as_dead(rh, tmp_path):
    """The harness fault the first build had: a scene that ticks twice built its ladder at the first clock, so at the second (39
    minutes later) the critical source read as down and the engine said L2 ``forbids opening``: a fault of the harness, said as a
    decision of the engine. Every tick restamps the sources (``keep_sources_fresh``)."""
    from rehearsal import half_day_world as w

    world = w.make_world(HALF, cache_file(tmp_path), tmp_path / "scratch")
    scene = w.build_engine(world, w.at(HALF, 12, 20), lot=False, strategy="long_term", candidate_strike=w.LOT_STRIKE, scratch_name="two")
    first = w.tick(scene, w.at(HALF, 12, 20))
    second = w.tick(scene, w.at(HALF, 12, 59))
    assert first.level.value == second.level.value, (first.level, second.level)
    assert not any("forbids opening" in e for e in second.errors), second.errors


def test_a_second_tick_after_the_floor_sale_still_opened_for_business(rh, tmp_path):
    """The behaviour the helper above protects, through the real stages: S7 at 12:59 (39 minutes after its sale at 12:20) says WINDOW,
    the engine's own note, and not ``NO_CANDIDATE`` from a ladder that read the chain as dead."""
    code, out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:59", "--no-closed-day")
    assert code == 0, out[-2000:] + err
    s7 = next(ln for ln in out.splitlines() if ln.strip().startswith("S7 "))
    assert "WINDOW" in s7 and "NO_CANDIDATE" not in s7, s7


def test_the_floor_label_stage_never_armed_the_floor(rh, tmp_path, monkeypatch):
    """S6 primes the floor with a fresh printed bid of +10% at 11:00. A prime that is itself a sale (the bid above the 15% target)
    proves nothing about the floor, and the stage says so (``PRIME_FAILED``), never a green label."""
    from rehearsal import half_day_world as w

    monkeypatch.setattr(w, "UPSIDE_BID", 12.00)
    code, out, _ = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28,12:50", "--no-closed-day")
    assert code == 1 and "PRIME_FAILED" in out, out[-2500:]


def test_the_rehearsal_sold_a_lot_it_never_held(rh, tmp_path):
    """The sale of S4 at 12:40 is a SALE of the lot the scenario holds: the in-process broker was handed exactly one sell order."""
    from rehearsal import half_day_world as w

    world = w.make_world(HALF, cache_file(tmp_path), tmp_path / "scratch")
    now = w.at(HALF, 12, 40)
    scene = w.build_engine(world, now, lot=True, strategy=None, scratch_name="unit")
    result = w.tick(scene, now)
    assert result.market_open and len(scene.broker.submitted) == 1
    intent = scene.broker.submitted[0]
    assert intent.meta.get("exit") and intent.legs[0].side.name == "SELL" and intent.legs[0].quote.occ_symbol == scene.lot_occ
    assert not scene.portfolio.open_positions
    held = w.build_engine(world, w.at(HALF, 12, 39), lot=True, strategy=None, scratch_name="unit2")
    w.tick(held, w.at(HALF, 12, 39))
    assert held.broker.submitted == [] and held.portfolio.open_positions, "12:39 sold the lot a minute early"


# ============================================================================== it places no order and writes nowhere else
def _imported_modules(tree) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
    return names


def _tree(path: pathlib.Path) -> ast.AST:
    return ast.parse(path.read_text(), filename=str(path))


FORBIDDEN_MODULES = ("tbot.broker.webull", "tbot.broker.registry", "webull", "dotenv", "requests", "httpx", "urllib.request", "http.client",
                     "socket", "aiohttp", "subprocess", "multiprocessing", "pty", "ctypes", "importlib")
"""Modules the tool may not import by any spelling: the Webull adapter and registry, an SDK, a .env loader, a network library, and
everything that starts a process or loads a module by a name given at run time."""
FORBIDDEN_NAME_CALLS = {"__import__", "exec", "eval", "compile", "Popen"}
FORBIDDEN_ATTRIBUTES = {"import_module", "system", "popen", "fork", "forkpty", "startfile", "posix_spawn", "posix_spawnp", "Popen",
                        "check_output", "check_call", "getoutput", "getstatusoutput", *{f"spawn{x}" for x in ("l", "le", "lp", "lpe", "v", "ve", "vp", "vpe")},
                        *{f"exec{x}" for x in ("l", "le", "lp", "lpe", "v", "ve", "vp", "vpe")}}
"""A process started or a module loaded by name, however it is spelled: ``__import__("tbot.broker.webull")``, ``importlib.import_module``,
``os.system``, ``os.popen``, ``os.exec*``, ``os.spawn*``, ``subprocess`` (its import is forbidden above)."""
FORBIDDEN_STRINGS = {"tbot.broker.webull", "tbot.broker.registry", "webull", "subprocess", "importlib"}
"""A string that names one of them, outside a docstring: ``getattr(tbot.broker, "webull")`` is an import by another name."""


def _docstring_nodes(tree) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                ids.add(id(first.value))
    return ids


def venue_or_process_problems(tree) -> list[str]:
    """Every way, in one parsed file, to reach a venue, a network library, an environment-chosen module or a started process. Docstrings
    are prose and are not read as code; everything else, a lazy import inside a function included, is."""
    problems: list[str] = []
    for name in _imported_modules(tree):
        for bad in FORBIDDEN_MODULES:
            if name == bad or name.startswith(bad + "."):
                problems.append(f"imports {name}")
    docs = _docstring_nodes(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_NAME_CALLS:
            problems.append(f"calls {node.func.id}()")
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTRIBUTES:
            problems.append(f"reaches .{node.attr}")
        named = (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs
                 and (node.value in FORBIDDEN_STRINGS or any(node.value.startswith(s + ".") for s in FORBIDDEN_STRINGS)))
        if named:
            problems.append(f"names {node.value!r}")
    return problems


def test_the_half_day_rehearsal_could_import_a_module_that_places_an_order():
    """AST, over both files and anywhere in them (a lazy import inside a function counts): no Webull adapter, no SDK, no venue
    registry, no .env loader, no network library, no dynamic import (``__import__``, ``importlib``) and no started process
    (``subprocess``, ``os.system``). The only broker modules the tool may import are the simulator and the fill type."""
    for path in MODULES:
        tree = _tree(path)
        assert venue_or_process_problems(tree) == [], (path.name, venue_or_process_problems(tree))
        brokers = {m for m in _imported_modules(tree) if m.startswith("tbot.broker")}
        assert brokers <= {"tbot.broker", "tbot.broker.base", "tbot.broker.base.Fill", "tbot.broker.simulator",
                           "tbot.broker.simulator.SimulatedBroker"}, brokers


HOSTILE = {
    "a dynamic import of the adapter": '__import__("tbot.broker.webull")',
    "importlib": 'import importlib\nimportlib.import_module("tbot.broker.webull")',
    "an import by name through a variable": 'name = "tbot." + "broker"\nmod = __import__(name)',
    "the adapter by getattr": 'getattr(tbot.broker, "webull")',
    "from tbot.broker import webull": "from tbot.broker import webull",
    "import tbot.broker.webull as w": "import tbot.broker.webull as w",
    "a subprocess": 'import subprocess\nsubprocess.run(["true"])',
    "os.system": 'import os\nos.system("true")',
    "os.popen": 'import os\nos.popen("true")',
    "os.execv": 'import os\nos.execv("/bin/true", ["true"])',
    "os.spawnl": 'import os\nos.spawnl(os.P_NOWAIT, "/bin/true", "true")',
    "multiprocessing": "import multiprocessing",
    "exec of a string": 'exec("import socket")',
    "eval of a string": 'eval("1 + 1")',
    "a socket": "import socket",
    "an http client": "import httpx",
}


@pytest.mark.parametrize("what", sorted(HOSTILE))
def test_the_venue_guard_saw_a_dynamic_import_or_a_started_process(what):
    """The guard above is worth something only if it SEES the ways round it. The first build's did not see ``__import__("tbot.broker.webull")``
    (the adapter by a function call) or a subprocess started by the tool: each of these hostile sources must be flagged."""
    assert venue_or_process_problems(ast.parse(HOSTILE[what])), what


def test_the_venue_guard_flagged_prose_or_innocent_code():
    """And the other way: a docstring that says the adapter is not imported, ``ast.literal_eval`` and a plain import are not flagged."""
    source = ('"""This file does not import tbot.broker.webull, subprocess or importlib."""\n'
              "import ast\nimport datetime as dt\nfrom tbot.broker.simulator import SimulatedBroker\n"
              'def f(text):\n    """webull subprocess"""\n    return ast.literal_eval(text)\n')
    assert venue_or_process_problems(ast.parse(source)) == []


def exit_rules_sources(call: ast.Call, name: str) -> dict[str, set[str]]:
    """``{ExitRules field: the settings keys its expression reads}`` of one ``ExitRules(...)`` call; ``name`` is the mapping's name
    in that code (``config`` in ``app.build``, ``cfg`` in the world)."""
    def keys(expr: ast.AST) -> set[str]:
        out: set[str] = set()
        for node in ast.walk(expr):
            if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == name
                    and isinstance(node.slice, ast.Constant)):
                out.add(node.slice.value)
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == name and node.args
                    and isinstance(node.args[0], ast.Constant)):
                out.add(node.args[0].value)
        return out
    return {kw.arg: keys(kw.value) for kw in call.keywords}


def drift(live: dict[str, set[str]], mine: dict[str, set[str]]) -> str:
    return (f"only in the live build: {sorted(set(live) - set(mine))}; only in the rehearsal's copy: {sorted(set(mine) - set(live))}; "
            f"different keys: {sorted(f for f in set(live) & set(mine) if live[f] != mine[f])}")


def test_the_rehearsals_exit_rules_drifted_from_the_exit_rules_the_bot_builds():
    """``exit_rules_from`` in the world is a COPY of the ``ExitRules(...)`` call of ``app.build`` (the engine of this tool must be given
    the rules the live engine is given, or every stage decides on other rules and the table says nothing about Friday). A copy drifts:
    a field the bot starts to set and the copy does not, or a field read from another key, changes what the stages decide while every
    test of the stages stays green. Read from the source of both: the same fields, each from the same settings keys."""
    live_tree = ast.parse((ROOT / "src" / "tbot" / "app.py").read_text())
    builds = [n for n in ast.walk(live_tree) if isinstance(n, ast.FunctionDef) and n.name == "build"]
    assert len(builds) == 1, "app.py must hold exactly one function named build"
    live_calls = [n.value for n in ast.walk(builds[0])
                  if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
                  and n.value.func.id == "ExitRules" and any(isinstance(x, ast.Name) and x.id == "exit_rules" for x in n.targets)]
    assert len(live_calls) == 1, "app.build must hold exactly one `exit_rules = ExitRules(...)`"
    copies = [n for n in ast.walk(_tree(WORLD)) if isinstance(n, ast.FunctionDef) and n.name == "exit_rules_from"]
    assert len(copies) == 1, "the world must hold exactly one exit_rules_from"
    mine_calls = [n.value for n in ast.walk(copies[0])
                  if isinstance(n, ast.Return) and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
                  and n.value.func.id == "ExitRules"]
    assert len(mine_calls) == 1, "exit_rules_from must return one ExitRules(...)"
    live, mine = exit_rules_sources(live_calls[0], "config"), exit_rules_sources(mine_calls[0], "cfg")
    assert len(live) >= 18, f"the live call sets {len(live)} fields: the reading of it is broken"
    assert live == mine, drift(live, mine)


def test_the_exit_rules_drift_guard_saw_a_dropped_field_or_a_changed_key():
    """The guard compares fields AND the keys each one reads; each of these copies must differ from the original."""
    base = 'ExitRules(a=float(cfg["x"]), b=bool(cfg["y"]), c=(cfg.get("p") is True and cfg.get("q") is True))'
    variants = {
        "a dropped field": 'ExitRules(a=float(cfg["x"]), c=(cfg.get("p") is True and cfg.get("q") is True))',
        "a field read from another key": 'ExitRules(a=float(cfg["x"]), b=bool(cfg["z"]), c=(cfg.get("p") is True and cfg.get("q") is True))',
        "a dropped half of a condition": 'ExitRules(a=float(cfg["x"]), b=bool(cfg["y"]), c=(cfg.get("p") is True))',
        "an added field": 'ExitRules(a=float(cfg["x"]), b=bool(cfg["y"]), c=(cfg.get("p") is True and cfg.get("q") is True), d=1)',
    }
    original = exit_rules_sources(ast.parse(base, mode="eval").body, "cfg")
    assert original == {"a": {"x"}, "b": {"y"}, "c": {"p", "q"}}
    for what, source in variants.items():
        assert exit_rules_sources(ast.parse(source, mode="eval").body, "cfg") != original, what


def test_the_half_day_rehearsal_built_an_engine_that_could_reach_a_venue():
    """One engine in the whole tool, its broker the in-process simulator (a thin subclass), ``dry_run`` False only there (a sale must
    be shown; a sale is a list entry), and ``submit`` named nowhere but inside that subclass."""
    engines = []
    trees = {path: _tree(path) for path in MODULES}
    for path, tree in trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if name == "Engine":
                    engines.append((path, node))
                if name.endswith(("Broker", "Client")):
                    assert name in {"SimulatedBroker", "RecordingBroker"}, f"{path.name} builds {name}"
            if isinstance(node, ast.Attribute):
                assert node.attr not in {"place_order", "cancel", "cancel_order", "amend", "preview", "replace_order", "place",
                                         "TradeClient"}, f"{path.name} reaches {node.attr}"
            if isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    for leaf in ast.walk(target):
                        named = leaf.id if isinstance(leaf, ast.Name) else leaf.attr if isinstance(leaf, ast.Attribute) else None
                        assert named != "dry_run", f"{path.name}:{node.lineno} assigns dry_run"
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"setattr", "delattr", "vars", "exec",
                                                                                                 "eval"}:
                assert not any(isinstance(a, ast.Constant) and a.value == "dry_run" for a in node.args), f"{path.name} rewrites dry_run"
                assert node.func.id not in {"exec", "eval"}, f"{path.name} calls {node.func.id}"
    assert len(engines) == 1 and engines[0][0] == WORLD, "exactly one engine is built, in the world module"
    node = engines[0][1]
    keywords = {k.arg: k.value for k in node.keywords}
    assert isinstance(keywords["dry_run"], ast.Constant) and keywords["dry_run"].value is False
    assert isinstance(keywords["broker"], ast.Name), "the broker is a name bound in the builder"
    tree = trees[WORLD]
    builder = next(f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name == "build_engine")
    bound = [a for a in ast.walk(builder) if isinstance(a, ast.Assign) and any(
        isinstance(t, ast.Name) and t.id == keywords["broker"].id for t in a.targets)]
    assert len(bound) == 1 and isinstance(bound[0].value, ast.Call) and bound[0].value.func.id == "RecordingBroker", "the broker is the recording simulator"
    cls = next(c for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and c.name == "RecordingBroker")
    assert [b.id for b in cls.bases if isinstance(b, ast.Name)] == ["SimulatedBroker"]
    inside = {id(n) for n in ast.walk(cls)}
    for path, tree in trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "submit":
                assert path == WORLD and id(node) in inside, f"{path.name}:{node.lineno} names submit outside RecordingBroker"


def test_the_half_day_rehearsal_read_the_environment_or_a_dotenv_file():
    for path in MODULES:
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Attribute):
                assert node.attr not in {"environ", "getenv"}, f"{path.name} reads the environment"
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not node.value.endswith(".env") and node.value != ".env", f"{path.name} names a .env file"


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_a_half_day_rehearsal_file_named_one_machines_home_directory(path):
    text = path.read_text()
    assert "/Users/" not in text and "/home/" not in text and "tejarao" not in text.lower()


@pytest.mark.parametrize("path", MODULES, ids=lambda p: p.name)
def test_the_half_day_rehearsal_imported_a_test_module(path):
    """The tool stands on its own: it builds its own chain, so an export without ``tests/`` runs it."""
    for name in _imported_modules(_tree(path)):
        assert name != "tests" and not name.startswith("tests."), f"{path.name} imports {name}"


def test_the_bot_depends_on_the_half_day_rehearsal_or_leaves_an_effect_at_import():
    for path in (ROOT / "src").rglob("*.py"):
        text = path.read_text()
        assert "rehearse_half_day" not in text and "half_day_world" not in text, path
    before_handlers = list(logging.getLogger().handlers)
    cwd_before = sorted(os.listdir("."))
    module = load_script("rehearse_half_day_import_effects")
    sys.modules.pop("rehearse_half_day_import_effects", None)
    assert module is not None
    assert list(logging.getLogger().handlers) == before_handlers
    assert sorted(os.listdir(".")) == cwd_before


def test_the_rehearsal_placed_an_order_or_wrote_the_live_folder(tmp_path):
    """The whole tool, as the operator runs it (a fresh interpreter), with HOME pointing at an empty folder and every socket refused:
    it succeeds, it writes only under ``--out`` and not one file anywhere else under HOME or the checkout, and the only orders are the
    in-process simulator's (printed as ``order(s) sent``)."""
    home = tmp_path / "home"
    (home / ".trading-bot").mkdir(parents=True)
    out = tmp_path / "out"
    cache = cache_file(tmp_path)
    guard = tmp_path / "guard"
    guard.mkdir()
    (guard / "sitecustomize.py").write_text(
        "import socket\n"
        "def _no(*a, **k):\n"
        "    raise AssertionError('the half-day rehearsal opened a network connection')\n"
        "socket.socket.connect = _no\n"
        "socket.create_connection = _no\n")
    repo_before = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=False,
                                 env={**os.environ, "GIT_CEILING_DIRECTORIES": str(ROOT.parent)}).stdout
    env = {"HOME": str(home), "PATH": os.environ.get("PATH", ""), "PYTHONPATH": f"{guard}{os.pathsep}{ROOT / 'src'}"}
    proc = subprocess.run([sys.executable, str(SCRIPT), "run", "--date", "2026-11-27", "--times", "12:28,12:40,13:05", "--no-closed-day",
                           "--config-cache", str(cache), "--out", str(out), "--json", "r.json"],
                          capture_output=True, text=True, timeout=300, check=False, env=env)
    assert proc.returncode == 0, proc.stdout[-2500:] + proc.stderr[-2500:]
    # the orders are COUNTED, and every one of them is the in-process simulator's: the table's sale at 12:40 is one order, the shadow
    # strategy's candidate is none, and the printed total is the sum of the cells (the first build's check here could not fail)
    doc = json.loads((out / "r.json").read_text())
    assert doc["orders_sent"] > 0 and doc["orders_sent"] == sum(r["orders"] for r in doc["stages"] + doc["thursday"]), doc["orders_sent"]
    assert f"Orders handed to the in-process simulator: {doc['orders_sent']} " in proc.stdout, proc.stdout[-800:]
    sale = [r for r in doc["stages"] if r["stage"] == "S4" and r["clock"] == "12:40"]
    assert len(sale) == 1 and sale[0]["actual"] == "SESSION_END" and sale[0]["orders"] == 1, sale
    assert all(r["orders"] == 0 for r in doc["stages"] if r["stage"] == "S2"), "a shadow strategy's candidate sent an order"
    leftovers = sorted(p for p in home.rglob("*") if p.is_file())
    assert leftovers == [], f"files written under HOME: {leftovers}"
    written = {p.relative_to(tmp_path).parts[0] for p in tmp_path.rglob("*") if p.is_file()}
    assert written <= {"out", "guard", "config_cache.json", "home"}, written
    repo_after = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=False,
                                env={**os.environ, "GIT_CEILING_DIRECTORIES": str(ROOT.parent)}).stdout
    assert repo_after == repo_before, "the run changed the working tree"


def test_the_half_day_rehearsal_opened_a_socket_in_process(rh, tmp_path, monkeypatch):
    def no(*_a, **_k):
        raise AssertionError("the half-day rehearsal opened a network connection")

    monkeypatch.setattr(socket.socket, "connect", no)
    monkeypatch.setattr(socket, "create_connection", no)
    code, out, err = go(rh, tmp_path, "run", "--date", "2026-11-27", "--times", "12:28,12:40", "--no-closed-day")
    assert code == 0, out[-2000:] + err


def test_the_sell_stage_sent_an_order_to_a_real_broker(rh, tmp_path):
    """Every order the world sends goes to ``RecordingBroker``; its class is the simulator's and nothing else."""
    from rehearsal import half_day_world as w

    from tbot.broker.simulator import SimulatedBroker

    assert issubclass(w.RecordingBroker, SimulatedBroker) and w.RecordingBroker.__mro__[2].__name__ == "Broker"
    world = w.make_world(HALF, cache_file(tmp_path), tmp_path / "scratch")
    scene = w.build_engine(world, w.at(HALF, 12, 28), lot=False, strategy="long_term", candidate_strike=w.LOT_STRIKE, scratch_name="s3x")
    w.tick(scene, w.at(HALF, 12, 28))
    assert type(scene.broker) is w.RecordingBroker and len(scene.broker.submitted) == 1
    assert scene.broker.submitted[0].legs[0].side.name == "BUY"
