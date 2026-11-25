"""``scripts/rehearse_half_day.py``: the rehearsal of a 13:00 early close (Fri 27 Nov 2026 and Thu 24 Dec 2026).

Plan row 18 (boxes #97 and #90), brief ``docs/audit/research/friday-half-day-2026-11-27-rehearsal-2026-11-24.md``. The tool asks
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


def test_the_half_day_rehearsal_could_import_a_module_that_places_an_order():
    """AST, over both files and anywhere in them (a lazy import inside a function counts): no Webull adapter, no SDK, no venue
    registry, no .env loader, no network library. The only broker modules the tool may import are the simulator and the fill type."""
    forbidden = ("tbot.broker.webull", "tbot.broker.registry", "webull", "dotenv", "requests", "httpx", "urllib.request", "http.client",
                 "socket", "aiohttp")
    for path in MODULES:
        mods = _imported_modules(_tree(path))
        for name in mods:
            for bad in forbidden:
                assert name != bad and not name.startswith(bad + "."), f"{path.name} imports {name}"
        brokers = {m for m in mods if m.startswith("tbot.broker")}
        assert brokers <= {"tbot.broker", "tbot.broker.base", "tbot.broker.base.Fill", "tbot.broker.simulator",
                           "tbot.broker.simulator.SimulatedBroker"}, brokers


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
                           "--config-cache", str(cache), "--out", str(out)],
                          capture_output=True, text=True, timeout=300, check=False, env=env)
    assert proc.returncode == 0, proc.stdout[-2500:] + proc.stderr[-2500:]
    assert "1 order(s) sent" not in proc.stdout or "ENTER" in proc.stdout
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
