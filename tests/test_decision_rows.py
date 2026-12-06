"""S1a of plan row 31 (25 Nov 2026): rows, decisions and windows, counted apart. Each test is named after the mistake it prevents.

THE MISTAKE. The opening drive's what-if record writes one row for every cycle in which its trigger is on. In the ten sessions
11 to 24 Nov 2026 that was 856 rows for about 67 decisions: the drive's OWN re-fire limits (a gap, a move that must change, a day
cap), applied to those rows, admit 67 fires. A reader that counts rows reads 856 trades. The independent-window sweep (40 windows
over the graded rows, 21 over the decision rows) is a different question again. Nothing computed the middle number. `macd_rsi` has
the same shape on a small scale: 6 rows for 4 signal bars.

What this module is: a pure reader. It copies the drive's re-fire rule (it may not import the drive: that imports `tbot.risk`),
so a PARITY test runs the REAL `OpeningDriveLog` beside the copy. The producer's sentences are the reader's contract, so the words
are pinned against the real producer. The 856-row fixture is a reduced copy of the ledger of 25 Nov 2026 (hindsight: the replay
uses today's settings for every session, sees only fires that left a row, and treats every what-if fire as filled).
"""
from __future__ import annotations

import ast
import builtins
import datetime as dt
import hashlib
import io
import json
import os
import pathlib
import random
import sqlite3
from collections import Counter

import pytest

import tbot
from tbot.config import DEFAULTS, load_config
from tbot.market_calendar import ET
from tbot.research import decision_rows as dr
from tbot.research import eod_review as er
from tbot.shadow_learning.compute import opening_drive as od
from tbot.shadow_learning.compute.opening_drive import ChartInput, OpeningDriveLog, read_drive
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import (
    load_decision_features,
    load_shadow_predictions,
    record_shadow_candidate,
    resolve_prediction,
)
from tests.chart_gate_tape import NOW, find_cut, tape
from tests.eod_review_fixture import prediction
from tests.test_chart_gate import _drive_bars

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
MODULE = SRC / "research" / "decision_rows.py"
FIXTURE = ROOT / "tests" / "fixtures" / "decision_rows_drive_10_sessions.json"
DRIVE = "opening_drive_confidence_refused"
MACD = "macd_rsi"
UTC = dt.UTC


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_code_under_test_is_this_checkout():
    """The venv is an editable install of the MAIN checkout; a worktree's pytest must import its own `src`."""
    assert pathlib.Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__
    assert pathlib.Path(dr.__file__).resolve() == MODULE.resolve()


# ------------------------------------------------------------------------------------------------ the real producer's words
_CACHE: dict[str, od.ChartVerdict] = {}


def _cfg() -> dict:
    """The shipped paper configuration, the drive's window open all session, as the live settings read it."""
    return load_config({}) | {"opening_drive_end_min": 360.0}


def _verdict(kind: str) -> od.ChartVerdict:
    """A REAL verdict of the real chart gate (record mode, the paper default): ``agrees``, ``veto`` or ``unreadable``."""
    if kind not in _CACHE:
        if kind == "unreadable":
            _CACHE[kind] = od.chart_agreement(None, "up", now=NOW, config=_cfg(), source="webull", mode="record",
                                              missing="no five-minute bars")
        else:
            closes = find_cut("up", ()) if kind == "agrees" else find_cut("up", ("a", "b"))
            _CACHE[kind] = od.chart_agreement(tape(closes, NOW), "up", now=NOW, config=_cfg(), source="webull", mode="record")
    return _CACHE[kind]


def _why(move: float | None, kind: str | None) -> str | None:
    """The sentence the drive stores in the row: its own clear-the-trigger words, then the chart verdict's words."""
    if kind is None:
        return None
    lead = f"{(move or 0.0):+.2%} from the 383.89 open clears +/-0.15% on a webull 1m bar 1.9 minutes old"
    return f"{lead}; {_verdict(kind).why}"


# ------------------------------------------------------------------------------------------------ builders
def at(day: dt.date, hour: int, minute: int = 0, second: int = 0, micro: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute, second, micro), tzinfo=ET)


D = dt.date(2026, 11, 24)                       # a Tuesday


def _row(when: dt.datetime, *, i: int, move: float | None = 0.004, kind: str | None = "veto", signal: str = DRIVE,
         graded: bool = True, occ: str | None = None, hold_h: float = 1.0):
    """A drive what-if row and its stored features, keyed the way ``load_decision_features`` keys them (UTC text)."""
    occ = occ or f"TSLA261204C{400000 + i:08d}"
    row = prediction(at=when, hold_h=hold_h, occ=occ, signal=signal, risk_allowed=False, refusing_rule="CONFIDENCE",
                     resolved=True, resolution="WIN" if graded else "UNKNOWN", pnl=10.0 if graded else None, rid=i)
    features = {"signal": signal, "market_date": when.astimezone(ET).date().isoformat(), "od_move": move,
                "od_why": _why(move, kind)}
    return row, {(when.astimezone(UTC).isoformat(), occ): features}


def _stream(spec: list[tuple]) -> tuple[list, dict]:
    """``spec`` is ``[(when, move, kind), ...]``: rows in that order, features merged."""
    rows, feats = [], {}
    for i, item in enumerate(spec, start=1):
        when, move, kind = item[0], item[1], item[2]
        extra = item[3] if len(item) > 3 else {}
        row, f = _row(when, i=i, move=move, kind=kind, **extra)
        rows.append(row)
        feats.update(f)
    return rows, feats


PAPER = dr.DriveRule.from_config(_cfg())


def _ids(decisions) -> list[int]:
    return [d.first.id for d in decisions]


# ================================================================================================ the real ten sessions
PER_DAY = {  # Eastern day: (rows, decisions, windows over the graded rows, windows over the graded decision rows)
    "2026-11-11": (28, 5, 5, 2), "2026-11-12": (31, 3, 4, 1), "2026-11-13": (2, 1, 1, 1), "2026-11-16": (9, 3, 3, 2),
    "2026-11-17": (2, 1, 1, 1), "2026-11-18": (100, 13, 5, 4), "2026-11-19": (260, 15, 6, 3), "2026-11-20": (14, 5, 3, 3),
    "2026-11-23": (150, 6, 6, 1), "2026-11-24": (260, 15, 6, 3),
}


def _ten_sessions() -> tuple[list, dict]:
    data = json.loads(FIXTURE.read_text())
    assert data["columns"] == ["cycle_at", "occ_symbol", "right", "od_move", "chart_agrees", "has_why", "graded"]
    rows, feats = [], {}
    for i, (cycle_at, occ, right, move, agrees, has_why, graded) in enumerate(data["rows"], start=1):
        when = dt.datetime.fromisoformat(cycle_at)
        row = prediction(at=when, hold_h=data["hold_hours"], occ=occ, right=right, signal=DRIVE, risk_allowed=False,
                         refusing_rule="CONFIDENCE", resolved=True, resolution="WIN" if graded else "UNKNOWN",
                         pnl=10.0 if graded else None, rid=i)
        rows.append(row)
        kind = None if not has_why else ("agrees" if agrees else "veto")
        feats[(cycle_at, occ)] = {"signal": DRIVE, "market_date": row.market_date.isoformat(), "od_move": move,
                                  "od_why": _why(move, kind)}
    return rows, feats


def test_856_drive_rows_were_read_as_856_decisions():
    """The ten sessions of 11 to 24 Nov: 856 rows are 67 decisions, 40 windows over the graded rows and 21 over the decision rows.
    A reader that counts rows reads 856 trades. The day of 24 Nov is the case of the brief: 260 rows, the day cap of 15 binding,
    6 windows over all rows and 3 over the decision rows. HINDSIGHT, today's settings for every session, a lower bound."""
    rows, feats = _ten_sessions()
    assert len(rows) == 856
    decisions = dr.drive_decisions(rows, feats, PAPER)
    assert len(decisions) == 67, f"{len(decisions)} decisions: a row count was read as a decision count"
    counts = dr.three_counts(rows, decisions, rule=PAPER)
    assert (counts["rows"], counts["decisions"], counts["windows_all_rows"], counts["windows_decision_rows"]) == (856, 67, 40, 21)
    assert counts["graded_rows"] == 850 and counts["rows"] - counts["graded_rows"] == 6
    assert counts["rows_per_decision"] == 12.78 and counts["graded_decisions"] == 64
    assert dr.three_counts(rows, decisions, rule=PAPER, features=feats)["rows_without_reading"] == 0
    assert counts["rows_without_reading"] is None, "not asked: unknown is not zero"
    assert counts["unit"] == dr.DRIVE_UNIT and counts["lower_bound"] is True
    assert sum(1 + d.repeats for d in decisions) == 856, "every row belongs to exactly one decision"
    for day, (n_rows, n_dec, w_all, w_dec) in PER_DAY.items():
        mine = [r for r in rows if r.market_date.isoformat() == day]
        ds = [d for d in decisions if d.first.market_date.isoformat() == day]
        c = dr.three_counts(mine, ds, rule=PAPER)
        assert (c["rows"], c["decisions"], c["windows_all_rows"], c["windows_decision_rows"]) == (n_rows, n_dec, w_all, w_dec), day
    # the day the cap binds: at most 15 a day, the 15th decision keeps every later row of the day
    day = [d for d in decisions if d.first.market_date.isoformat() == "2026-11-24"]
    assert len(day) == PAPER.max_fires_per_day == 15
    assert day[-1].repeats == 84, "the 84 rows after the 15th decision (12:57 ET) belong to the day cap, and are counted with it"


def test_the_ten_sessions_fixture_is_the_ledger_it_says_it_is():
    """The fixture is a reduced copy of the ledger: 856 rows in the ten sessions, none before 11 Nov, none after 24 Nov."""
    rows, _ = _ten_sessions()
    days = Counter(r.market_date.isoformat() for r in rows)
    assert dict(days) == {d: v[0] for d, v in PER_DAY.items()}


# ================================================================================================ parity with the real drive log
def _real_args(cfg: dict, agrees: bool) -> dict:
    """What ``read_drive`` hands ``OpeningDriveLog.blocked``, written out from its own lines (the helpers are the real ones)."""
    gap = float(cfg.get("drive_refire_min_gap_min", 120.0))
    change = od._refire_change(cfg)
    if agrees:
        gap = min(gap, od._chart_number(cfg, od.CHART_REFIRE_GAP_KEY))
        change = min(change, od._chart_number(cfg, od.MOVE_CHANGE_AGREES_KEY))
    return {"limit": int(cfg.get("opening_drive_max_fires_per_day", 1) or 1), "min_gap_min": gap, "min_move_change": change,
            "directional": cfg.get(od.DIRECTIONAL_KEY, False) is True}


def _branch(why: str | None) -> str:
    if why is None:
        return "fire"
    if why.startswith("already fired"):
        return "day cap"
    if why.startswith("fired ") and " ago" in why:
        return "gap"
    if why.startswith("cannot tell whether"):
        return "no move"
    return "move change"


def _events(rng: random.Random, n: int) -> list[tuple[dt.datetime, float | None, bool]]:
    when = at(D, 9, 31, 20)
    move = rng.uniform(-0.006, 0.006)
    out = []
    for _ in range(n):
        when += dt.timedelta(seconds=rng.choice([60, 60, 60, 61, 59, 45, 90, 120, 300, 600, 1800]),
                             microseconds=rng.randrange(0, 999999))
        r = rng.random()
        if r < 0.1:
            move += rng.choice([-1, 1]) * rng.uniform(0.004, 0.012)             # a jump, often across the open
        else:
            move += rng.gauss(0.0, 0.0012)
        out.append((when, None if rng.random() < 0.04 else move, rng.random() < 0.5))
    return out


def _real_fires(cfg: dict, events, *, agrees_override: bool | None = None) -> tuple[list[int], Counter]:
    log = OpeningDriveLog(path=None)
    fires, why = [], Counter()
    for i, (when, move, agrees) in enumerate(events):
        agrees = agrees if agrees_override is None else agrees_override
        reason = log.blocked(when.date(), move=move, now=when, **_real_args(cfg, agrees))
        why[_branch(reason)] += 1
        if reason is None:
            log.record(when.date(), occ_symbol=f"X{i}", direction="up" if (move or 0.0) > 0 else "down", move=move, at=when)
            fires.append(i)
    return fires, why


def _replayed_fires(cfg: dict, events, *, agrees_override: bool | None = None) -> list[int]:
    rows, feats = [], {}
    for i, (when, move, agrees) in enumerate(events):
        use = agrees if agrees_override is None else agrees_override
        row, f = _row(when, i=i + 1, move=move, kind="agrees" if use else "veto", occ=f"X{i}")
        rows.append(row)
        feats.update(f)
    return [int(d.first.occ_symbol[1:]) for d in dr.drive_decisions(rows, feats, dr.DriveRule.from_config(cfg))]


PARITY_CONFIGS = {
    "paper (the live settings)": _cfg(),
    "symmetric re-fire": _cfg() | {"drive_refire_directional": False},
    "a thirty minute base gap": _cfg() | {"drive_refire_min_gap_min": 30.0},
    "a cap of three": _cfg() | {"opening_drive_max_fires_per_day": 3},
    "a wide change and a narrow chart change": _cfg() | {"drive_refire_min_move_change": 0.006,
                                                         "drive_refire_min_move_change_when_chart_agrees": 0.0005},
    "no chart speed-up": _cfg() | {"drive_refire_min_move_change_when_chart_agrees": 0.003, "drive_refire_gap_chart_agrees_min": 60.0},
    "a base change under the chart's": _cfg() | {"drive_refire_min_move_change": 0.001,
                                                  "drive_refire_min_move_change_when_chart_agrees": 0.002},
}


def test_the_replayed_drive_rule_disagreed_with_the_real_drive_log():
    """The copy of the re-fire rule drifted from `OpeningDriveLog.blocked` (the real class on an in-memory log): random sequences
    of fires, signed moves, moves that jump across the open, an unknown move, a chart that agrees or not, under seven settings. Every
    branch of the real rule is exercised (cap, gap, move change, no move), and the replay picks the same fires."""
    seen: Counter = Counter()
    chart_mattered = 0
    for name, cfg in PARITY_CONFIGS.items():
        rng = random.Random(f"decision-rows-{name}")
        for _ in range(40):
            events = _events(rng, rng.choice([8, 16, 30, 60]))
            real, why = _real_fires(cfg, events)
            seen.update(why)
            assert _replayed_fires(cfg, events) == real, (name, [(w.strftime("%H:%M:%S"), m, a) for w, m, a in events])
            if _real_fires(cfg, events, agrees_override=False)[0] != real:
                chart_mattered += 1
    for branch in ("fire", "day cap", "gap", "move change", "no move"):
        assert seen[branch] >= 25, (branch, seen)
    assert chart_mattered >= 12, "the sequences never made a chart that agrees change a decision: the parity proves nothing about it"


@pytest.mark.parametrize("directional", [True, False])
@pytest.mark.parametrize("change", [0.003, 0.0015])
def test_a_float_noise_boundary_blocked_a_move_that_the_drive_lets_through(directional, change):
    """The drive compares ``gained + 1e-9`` with the change on the directional branch and NOTHING on the symmetric one: 0.01 to
    0.013 is "0.003 further" to a person and 0.002999999999999999 to the machine. The replay does what the real log does at the
    boundary, on both branches (`_MOVE_EPS` is the drive's own, copied and pinned)."""
    cfg = _cfg() | {"drive_refire_directional": directional, "drive_refire_min_move_change": change,
                    "drive_refire_min_move_change_when_chart_agrees": change}
    prior = 0.01
    move = round(prior + change, 4)
    assert move - prior < change, "the pair is not a float-noise pair"
    events = [(at(D, 9, 40), prior, False), (at(D, 9, 50), move, False)]
    real, _ = _real_fires(cfg, events)
    assert real == ([0, 1] if directional else [0])
    assert _replayed_fires(cfg, events) == real


def test_a_gap_of_exactly_the_minimum_was_blocked_or_a_second_short_was_let_through():
    """The gap test is strict: exactly one minute is enough, one second short is not."""
    cfg = _cfg()
    for seconds, expected in ((60, [0, 1]), (59, [0]), (61, [0, 1])):
        events = [(at(D, 9, 40, 0), 0.004, False), (at(D, 9, 40, 0) + dt.timedelta(seconds=seconds), 0.0075, False)]
        real, _ = _real_fires(cfg, events)
        assert real == expected, (seconds, real)
        assert _replayed_fires(cfg, events) == real, seconds


def test_the_replay_assumed_numbers_read_drive_does_not_pass_the_log():
    """`read_drive` is run for real, with a log that records what it was asked, on a chart that agrees, a chart that does not (the
    paper default is `record`: the fire goes ahead and says so) and no chart at all. The four numbers the replay assumes are the
    four the drive passed."""
    cfg = _cfg() | {"drive_refire_min_gap_min": 30.0}                 # so the chart's gap of 10 shortens the base of 30
    calls: list[dict] = []

    class Spy(OpeningDriveLog):
        def blocked(self, day, **kw):
            calls.append(kw)
            return super().blocked(day, **kw)

    rule = dr.DriveRule.from_config(cfg)
    series = _drive_bars(open_px=400.0, last_px=402.0)
    for kind in ("agrees", "veto", None):
        chart = ChartInput(tape(find_cut("up", ()) if kind == "agrees" else find_cut("up", ("a", "b")), NOW), "webull") \
            if kind else None
        reading = read_drive(now=NOW, series=series, config=cfg, drive_log=Spy(path=None), venue_is_remote=False, chart=chart)
        assert reading.fires is True, (kind, reading.why)
        agrees = dr.CHART_AGREES_MARKER in reading.why
        assert agrees is (kind == "agrees"), (kind, reading.why)
        call = calls[-1]
        assert call["min_gap_min"] == rule.gap_for(agrees), kind
        assert call["min_move_change"] == rule.change_for(agrees), kind
        assert call["limit"] == rule.max_fires_per_day and call["directional"] is rule.directional, kind
    assert rule.gap_for(True) == 10.0 and rule.gap_for(False) == 30.0, "the chart's gap shortens the base, never lengthens it"
    assert rule.change_for(True) == 0.0015 and rule.change_for(False) == 0.003


GRID = [
    {},
    {"drive_refire_min_gap_min": 30.0, "drive_refire_directional": False, "opening_drive_max_fires_per_day": 1},
    {"drive_refire_min_gap_min": 5.0, "drive_refire_gap_chart_agrees_min": 9.0, "opening_drive_max_fires_per_day": 0},
    {"drive_refire_min_move_change_when_chart_agrees": 0.5},                   # out of its range: the drive reads its default
    {"drive_refire_gap_chart_agrees_min": float("nan")},
    {"drive_refire_min_move_change_when_chart_agrees": True},                   # a bool is not a number
    {"drive_refire_directional": "yes"},                                        # only a real True is on
    {"opening_drive_max_fires_per_day": None},
    {"drive_refire_min_move_change": 0.005, "drive_refire_min_move_change_when_chart_agrees": 0.002},
    {"drive_refire_min_move_change": 0.001, "drive_refire_min_move_change_when_chart_agrees": 0.002},   # the chart's is the larger
]


@pytest.mark.parametrize("over", GRID, ids=[str(g)[:60] for g in GRID])
def test_the_replay_read_a_setting_differently_from_the_drive(over):
    """`DriveRule.from_config` against the drive's own helpers, over missing, out-of-range, non-numeric and unusual values."""
    cfg = _cfg() | over
    rule = dr.DriveRule.from_config(cfg)
    for agrees in (False, True):
        real = _real_args(cfg, agrees)
        assert rule.gap_for(agrees) == real["min_gap_min"], (over, agrees)
        assert rule.change_for(agrees) == real["min_move_change"], (over, agrees)
    real = _real_args(cfg, False)
    assert rule.max_fires_per_day == real["limit"] and rule.directional is real["directional"]


def test_a_configuration_with_no_drive_keys_was_read_as_the_paper_values():
    """A hand-built configuration with no drive keys: the drive reads a gap of 120 minutes, a cap of one a day, the shipped change and
    no direction. The replay reads the same, never the paper values it might have preferred."""
    rule = dr.DriveRule.from_config({})
    real = _real_args({}, False)
    assert (rule.max_fires_per_day, rule.gap_for(False), rule.change_for(False), rule.directional) == (
        real["limit"], real["min_gap_min"], real["min_move_change"], real["directional"])
    assert rule.max_fires_per_day == 1 and rule.gap_for(False) == 120.0 and rule.directional is False


def test_the_replayed_keys_and_constants_were_not_the_drives():
    """A copy of a number is what is left behind when the number moves (DRIVE-TRIGGER, `test_a_hard_coded_point_three_percent_survived_
    the_key_change`). The setting names and the drive's boundary slack are the real module's."""
    assert dr.KEYS == {"limit": "opening_drive_max_fires_per_day", "gap": "drive_refire_min_gap_min",
                       "chart_gap": od.CHART_REFIRE_GAP_KEY, "change": od.MOVE_CHANGE_KEY,
                       "chart_change": od.MOVE_CHANGE_AGREES_KEY, "directional": od.DIRECTIONAL_KEY}
    assert dr.MOVE_EPS == od._MOVE_EPS
    for key in dr.KEYS.values():
        assert key in DEFAULTS, key


# ================================================================================================ the producer's words
def test_the_chart_agrees_words_changed_and_the_replay_used_the_strict_change():
    """The drive stores its own sentence in the row; the replay reads "chart agrees (" out of it to choose between the strict move
    change (0.30%) and the speed-up (0.15%). A producer's text is the reader's contract: the marker is pinned against the REAL chart
    gate, in both of its modes and on all three of its answers. If the words change, this fails, and the replay would otherwise have
    used the strict change for every row without a word."""
    for mode in ("record", "veto"):
        passed = od.chart_agreement(tape(find_cut("up", ()), NOW), "up", now=NOW, config=_cfg(), source="webull", mode=mode)
        vetoed = od.chart_agreement(tape(find_cut("up", ("a", "b")), NOW), "up", now=NOW, config=_cfg(), source="webull", mode=mode)
        unread = od.chart_agreement(None, "up", now=NOW, config=_cfg(), source="webull", mode=mode, missing="no five-minute bars")
        assert passed.passed and dr.CHART_AGREES_MARKER in passed.why, (mode, passed.why)
        assert vetoed.state == "veto" and dr.CHART_AGREES_MARKER not in vetoed.why, (mode, vetoed.why)
        assert unread.state == "unreadable" and dr.CHART_AGREES_MARKER not in unread.why, (mode, unread.why)
    # the row's sentence is the drive's own `why`, the verdict's words after "; ": the marker survives that composition
    reading = read_drive(now=NOW, series=_drive_bars(open_px=400.0, last_px=402.0), config=_cfg(), drive_log=None,
                         venue_is_remote=False, chart=ChartInput(tape(find_cut("up", ()), NOW), "webull"))
    assert reading.fires and dr.CHART_AGREES_MARKER in reading.why
    # and the replay: 0.2% further is a decision on a chart that agrees and not on one that does not
    for kind, expected in (("agrees", 2), ("veto", 1), ("unreadable", 1), (None, 1)):
        rows, feats = _stream([(at(D, 9, 40), 0.0100, kind), (at(D, 9, 50), 0.0120, kind)])
        assert len(dr.drive_decisions(rows, feats, PAPER)) == expected, kind


def test_a_row_with_no_stored_sentence_got_the_loose_change():
    """The 59 rows of 11 and 12 Nov were written before the drive stored its sentence. No sentence is no chart verdict: the strict
    change applies, never the speed-up."""
    rows, feats = _stream([(at(D, 9, 40), 0.0100, None), (at(D, 9, 50), 0.0120, None)])
    assert _ids(dr.drive_decisions(rows, feats, PAPER)) == [1]
    # a sentence that exists but says nothing about the chart is the same
    rows, feats = _stream([(at(D, 9, 40), 0.0100, "veto"), (at(D, 9, 50), 0.0120, "veto")])
    assert _ids(dr.drive_decisions(rows, feats, PAPER)) == [1]


# ================================================================================================ unknown is not a fire
def test_a_drive_row_with_no_move_was_called_a_later_fire():
    """A later row whose move is unknown, or that has no feature row at all, is not a fire: the real log says "cannot tell whether
    this is a new move or the one already traded". A first row of the day with no move IS the day's first fire: the log was empty."""
    spec = [(at(D, 9, 40), 0.004, "veto"), (at(D, 9, 50), None, "veto"), (at(D, 10, 0), 0.0075, "veto"), (at(D, 10, 10), 0.012, "veto")]
    rows, feats = _stream(spec)
    del feats[(rows[3].cycle_at.astimezone(UTC).isoformat(), rows[3].occ_symbol)]       # the last row has no feature row
    assert _ids(dr.drive_decisions(rows, feats, PAPER)) == [1, 3]
    assert [d.repeats for d in dr.drive_decisions(rows, feats, PAPER)] == [1, 1]
    # the figure counts the two rows it could not read: one whose stored move is empty and one with no feature row at all
    assert dr.three_counts(rows, dr.drive_decisions(rows, feats, PAPER), rule=PAPER, features=feats)["rows_without_reading"] == 2
    # a non-finite or boolean move is unknown too
    for bad in (float("nan"), float("inf"), True):
        rows, feats = _stream([(at(D, 9, 40), 0.004, "veto"), (at(D, 9, 50), bad, "veto")])
        assert _ids(dr.drive_decisions(rows, feats, PAPER)) == [1], bad


def test_rows_with_no_stored_reading_were_counted_without_a_word():
    """The loader of the feature rows answers `{}` when the table cannot be read. Every later drive row then has no move and is not a
    fire: one decision a day, which is the rule and is not the day's count. The figure says how many rows it could not read."""
    rows, feats = _stream([(at(D, 9, 40 + 2 * k), 0.004 + 0.004 * k, "veto") for k in range(6)])
    assert len(dr.drive_decisions(rows, feats, PAPER)) == 6
    blind = dr.drive_decisions(rows, {}, PAPER)
    assert len(blind) == 1
    c = dr.three_counts(rows, blind, rule=PAPER, features={})
    assert c["rows_without_reading"] == 6 and "6 rows had no stored move" in c["text"] and "not counted as a fire" in c["text"]
    ok = dr.three_counts(rows, dr.drive_decisions(rows, feats, PAPER), rule=PAPER, features=feats)
    assert ok["rows_without_reading"] == 0 and "no stored move" not in ok["text"]
    assert dr.three_counts(rows, blind, rule=PAPER)["rows_without_reading"] is None
    # macd_rsi: a row with no bar stamp is a decision of its own, and the figure says how many there were
    mrows, mfeats = _macd(ids={3015, 3019, 3110, 3120})
    c = dr.three_counts(mrows, dr.macd_rsi_decisions(mrows, {}), features={})
    assert (c["decisions"], c["rows_without_reading"]) == (4, 4) and "4 rows had no stored bar stamp" in c["text"]
    c = dr.three_counts(mrows, dr.macd_rsi_decisions(mrows, mfeats), features=mfeats)
    assert (c["decisions"], c["rows_without_reading"]) == (2, 0)


def test_a_days_first_row_with_no_move_was_dropped_from_the_decisions():
    """The first row of a day is a fire whether or not its move is known (nothing has fired, so nothing blocks it); every later row
    is then judged against an unknown move and blocked, as the real log does after `record(move=None)`."""
    rows, feats = _stream([(at(D, 9, 40), None, "veto"), (at(D, 9, 50), 0.02, "veto"), (at(D, 10, 0), 0.05, "veto")])
    assert _ids(dr.drive_decisions(rows, feats, PAPER)) == [1]
    log = OpeningDriveLog(path=None)
    log.record(D, occ_symbol="X", direction="up", move=None, at=at(D, 9, 40))
    assert log.blocked(D, move=0.02, now=at(D, 9, 50), **_real_args(_cfg(), False)) is not None


def test_a_feature_row_of_another_signal_was_read_as_this_rows():
    """The feature table is unique on (cycle_at, contract) and keeps the signal of the row that wrote it: another signal's feature row
    is not this row's reading."""
    rows, feats = _stream([(at(D, 9, 40), 0.004, "veto"), (at(D, 9, 50), 0.0075, "veto")])
    key = (rows[1].cycle_at.astimezone(UTC).isoformat(), rows[1].occ_symbol)
    feats[key] = {**feats[key], "signal": "opening_drive_arm_N0"}
    assert _ids(dr.drive_decisions(rows, feats, PAPER)) == [1]


def test_the_replay_found_a_row_only_under_one_spelling_of_its_stamp():
    """A feature key is the writer's own text (UTC). A key spelled with the Eastern offset, which is what `isoformat` gives a row read
    back in Eastern time, is found too; a key that is the same instant in another spelling the writer never used is not invented."""
    rows, _ = _stream([(at(D, 9, 40), 0.004, "veto"), (at(D, 9, 50), 0.0075, "veto")])
    eastern = {(r.cycle_at.isoformat(), r.occ_symbol): {"signal": DRIVE, "od_move": m, "od_why": _why(m, "veto")}
               for r, m in zip(rows, (0.004, 0.0075), strict=True)}
    assert _ids(dr.drive_decisions(rows, eastern, PAPER)) == [1, 2]
    zulu = {(r.cycle_at.astimezone(UTC).isoformat().replace("+00:00", "Z"), r.occ_symbol): v
            for r, v in zip(rows, eastern.values(), strict=True)}
    assert _ids(dr.drive_decisions(rows, zulu, PAPER)) == [1], "a spelling the writer never used is not guessed"


# ================================================================================================ days, order, streams
def test_the_replay_grouped_the_days_by_the_utc_date():
    """A fire at 21:30 ET is the next day in UTC. The log is keyed on the Eastern date: the late row and the next morning's first row
    are two days, each with a first fire."""
    late = dt.datetime.combine(D, dt.time(21, 30), tzinfo=ET)
    rows, feats = _stream([(late, 0.004, "veto"), (at(D + dt.timedelta(days=1), 9, 31), 0.0041, "veto"),
                           (at(D + dt.timedelta(days=1), 9, 32), 0.0042, "veto")])
    assert late.astimezone(UTC).date() == D + dt.timedelta(days=1)
    assert _ids(dr.drive_decisions(rows, feats, PAPER)) == [1, 2]


def test_the_decisions_depended_on_the_input_order():
    """The same rows in any order give the same decisions: the replay sorts by time, then rank, contract and id."""
    spec = [(at(D, 9, 40) + dt.timedelta(minutes=2 * k), 0.004 + 0.0012 * (k % 7) * (1 if k % 3 else -1), "agrees" if k % 2 else "veto")
            for k in range(30)]
    rows, feats = _stream(spec)
    base = _ids(dr.drive_decisions(rows, feats, PAPER))
    rng = random.Random(7)
    for _ in range(20):
        shuffled = rows[:]
        rng.shuffle(shuffled)
        assert _ids(dr.drive_decisions(shuffled, feats, PAPER)) == base


def test_a_mixed_stream_was_replayed_as_one():
    """The drive's what-if rows, its experiment arms and the desk's mirror are different streams; the replay of one rule over a mix
    is a number about nothing (F13: the plain and the mirror rows of the desk were pooled and gave two answers)."""
    rows, feats = _stream([(at(D, 9, 40), 0.004, "veto"), (at(D, 9, 50), 0.0075, "veto", {"signal": "opening_drive_arm_N0"})])
    with pytest.raises(dr.MixedStreams):
        dr.drive_decisions(rows, feats, PAPER)
    with pytest.raises(dr.MixedStreams):
        dr.macd_rsi_decisions(rows, feats)
    assert dr.drive_decisions([], feats, PAPER) == [] and dr.macd_rsi_decisions([], feats) == []


def test_a_row_with_a_naive_stamp_was_read_as_utc():
    """A naive stamp is an error, never a default to UTC (CLAUDE.md section 1): the row is no decision, and it is counted."""
    rows, feats = _stream([(at(D, 9, 40), 0.004, "veto"), (at(D, 9, 50), 0.0075, "veto")])
    naive = dt.datetime(2026, 11, 24, 15, 0)
    rows.append(prediction(at=naive, occ="TSLA261204C00999999", signal=DRIVE, risk_allowed=False, resolution="WIN", rid=99))
    decisions = dr.drive_decisions(rows, feats, PAPER)
    assert _ids(decisions) == [1, 2]
    counts = dr.three_counts(rows, decisions, rule=PAPER)
    assert counts["rows"] == 3 and counts["unplaced_rows"] == 1 and counts["decisions"] == 2


# ================================================================================================ macd_rsi
MACD_ROWS = [  # (id, cycle_at, contract, risk allowed, refusing rule, result, pnl, the stored signal bar), as the ledger holds them
    (1175, "2026-10-28T14:15:29.503506+00:00", "TSLA261102C00422500", True, None, "WIN", 21.0, None),
    (2019, "2026-11-18T19:37:38.850729+00:00", "TSLA261127C00420000", False, "R7", "LOSS", -5.0, "2026-11-18T14:30:00-05:00"),
    (2515, "2026-11-20T17:12:53.285691+00:00", "TSLA261127C00390000", True, None, "LOSS", -15.0, "2026-11-20T12:05:00-05:00"),
    (3015, "2026-11-24T15:53:07.729633+00:00", "TSLA261211C00430000", True, None, "LOSS", -64.0, "2026-11-24T10:45:00-05:00"),
    (3019, "2026-11-24T15:54:07.903826+00:00", "TSLA261202C00420000", True, None, "LOSS", -31.0, "2026-11-24T10:45:00-05:00"),
    (3110, "2026-11-24T16:25:14.035237+00:00", "TSLA261204C00400000", True, None, "WIN", 150.0, "2026-11-24T11:20:00-05:00"),
    (3120, "2026-11-24T16:28:14.633185+00:00", "TSLA261204C00400000", True, None, "WIN", 180.0, "2026-11-24T11:20:00-05:00"),
]


def _macd(ids=None, *, drop_features=()):
    rows, feats = [], {}
    for rid, cycle_at, occ, allowed, rule, result, pnl, bar in MACD_ROWS:
        if ids is not None and rid not in ids:
            continue
        when = dt.datetime.fromisoformat(cycle_at)
        rows.append(prediction(at=when, occ=occ, signal=MACD, risk_allowed=allowed, refusing_rule=rule, resolution=result, pnl=pnl,
                               rid=rid, right="C"))
        if bar is not None and rid not in drop_features:
            feats[(cycle_at, occ)] = {"signal": MACD, "market_date": when.astimezone(ET).date().isoformat(), "mr_bar_ts": bar}
    return rows, feats


def test_one_macd_rsi_signal_bar_was_counted_as_two_decisions():
    """24 Nov: 4 rows for 2 signal bars (10:45 and 11:20). The last ten sessions: 6 rows, 4 bars, 3 windows over the rows and 3 over
    the bars. The own rows with risk allowed (5): 3 bars, 2 windows over the rows, 2 over the bars."""
    rows, feats = _macd(ids={3015, 3019, 3110, 3120})
    decisions = dr.macd_rsi_decisions(rows, feats)
    assert [d.first.id for d in decisions] == [3015, 3110] and [d.repeats for d in decisions] == [1, 1]
    assert all(d.unit == dr.SIGNAL_BAR_UNIT for d in decisions)
    rows, feats = _macd(ids={2019, 2515, 3015, 3019, 3110, 3120})
    c = dr.three_counts(rows, dr.macd_rsi_decisions(rows, feats))
    assert (c["rows"], c["decisions"], c["windows_all_rows"], c["windows_decision_rows"]) == (6, 4, 3, 3)
    own = [r for r in rows if r.risk_allowed]
    c = dr.three_counts(own, dr.macd_rsi_decisions(own, feats))
    assert (c["rows"], c["decisions"], c["windows_all_rows"], c["windows_decision_rows"]) == (5, 3, 2, 2)
    assert c["unit"] == dr.SIGNAL_BAR_UNIT and c["lower_bound"] is True


def test_two_macd_rsi_rows_on_two_contracts_for_one_bar_kept_the_second():
    """The 10:53 and 10:54 rows of 24 Nov are two contracts for ONE bar. The first stays (the decision is when the strategy first
    proposed), whatever order the rows come in."""
    rows, feats = _macd(ids={3015, 3019})
    for order in (rows, rows[::-1]):
        (only,) = dr.macd_rsi_decisions(order, feats)
        assert only.first.id == 3015 and only.first.occ_symbol == "TSLA261211C00430000" and only.repeats == 1


def test_a_macd_rsi_row_with_no_bar_stamp_was_merged_with_another():
    """The 28 Oct row predates the bar-stamp column: it has no stamp, so it is its own decision, never merged with a bar."""
    rows, feats = _macd()
    decisions = dr.macd_rsi_decisions(rows, feats)
    assert [d.first.id for d in decisions] == [1175, 2019, 2515, 3015, 3110]
    # a feature row that exists but whose stamp is empty or not a time is a bar of its own text, never a merge with another bar
    rows, feats = _macd(ids={3015, 3019, 3110})
    feats[(rows[1].cycle_at.astimezone(UTC).isoformat(), rows[1].occ_symbol)]["mr_bar_ts"] = ""
    assert [d.first.id for d in dr.macd_rsi_decisions(rows, feats)] == [3015, 3019, 3110]


def test_two_macd_rsi_rows_with_no_bar_stamp_were_merged_into_one_decision():
    """Unknown is not a repeat: two rows that each lack a bar stamp are two decisions, not one bar called "none"."""
    rows, feats = _macd(ids={1175, 3015}, drop_features={3015})
    assert len(feats) == 0 and [d.first.id for d in dr.macd_rsi_decisions(rows, feats)] == [1175, 3015]
    assert [d.repeats for d in dr.macd_rsi_decisions(rows, feats)] == [0, 0]


def test_a_macd_rsi_bar_stamp_in_another_offset_split_one_bar():
    """10:45 ET is 15:45 UTC: the same bar spelled two ways is one bar."""
    rows, feats = _macd(ids={3015, 3019})
    key = (rows[1].cycle_at.astimezone(UTC).isoformat(), rows[1].occ_symbol)
    feats[key] = {**feats[key], "mr_bar_ts": "2026-11-24T15:45:00+00:00"}
    assert [d.first.id for d in dr.macd_rsi_decisions(rows, feats)] == [3015]


def test_the_one_position_cap_was_not_the_window_sweep():
    """"One open position at a time with the what-if hold" (a new decision only at or after the previous one's end) is exactly the
    window sweep: the module does not repeat it and says so. Checked against a plain replay of the cap over the real rows."""
    rows, feats = _macd(ids={2515, 3015, 3019, 3110, 3120})
    decisions = dr.macd_rsi_decisions(rows, feats)
    open_until, kept = None, []
    for d in sorted(decisions, key=lambda d: d.first.cycle_at):
        if open_until is None or d.first.cycle_at >= open_until:
            kept.append(d)
            open_until = d.first.resolve_after
    assert len(kept) == dr.three_counts(rows, decisions)["windows_decision_rows"] == 2
    said = " ".join(dr.__doc__.split()).lower()
    assert "one open position at a time, with the what-if hold, is exactly the window sweep" in said


# ================================================================================================ counts
def test_a_drive_fire_with_no_row_was_counted_as_zero():
    """A fire that left no row (no contract, not priced: the S-C2 funnel) is invisible here. Zero rows is not a measured zero, and
    every figure says it is a lower bound, an estimate and a hindsight replay, with the settings it was made at."""
    empty = dr.three_counts([], [], rule=PAPER, unit=dr.DRIVE_UNIT)
    assert (empty["rows"], empty["decisions"], empty["windows_all_rows"], empty["windows_decision_rows"]) == (0, 0, 0, 0)
    assert empty["lower_bound"] is True and empty["rows_per_decision"] is None
    text = empty["text"]
    for needle in ("lower bound", "not a measured zero", "no row", "today's settings", "hindsight", "estimate"):
        assert needle in text, (needle, text)
    rows, feats = _stream([(at(D, 9, 40), 0.004, "veto"), (at(D, 9, 50), 0.0041, "veto")])
    c = dr.three_counts(rows, dr.drive_decisions(rows, feats, PAPER), rule=PAPER)
    assert c["lower_bound"] is True and "lower bound" in c["text"]
    macd_text = dr.three_counts([], [], unit=dr.SIGNAL_BAR_UNIT)["text"]
    assert "lower bound" in macd_text and "signal bar that left no row" in macd_text


def test_the_settings_were_not_printed_with_the_figure():
    """Every drive figure carries the numbers it was replayed at (the review reads effective settings; they have held since 13 Oct)."""
    rows, feats = _stream([(at(D, 9, 40), 0.004, "veto"), (at(D, 9, 50), 0.0075, "veto")])
    c = dr.three_counts(rows, dr.drive_decisions(rows, feats, PAPER), rule=PAPER)
    assert c["settings"] == {"max_fires_per_day": 15, "min_gap_min": 1.0, "chart_gap_min": 10.0, "min_move_change": 0.003,
                             "chart_move_change": 0.0015, "directional": True}
    for needle in ("1.0 min", "0.30%", "0.15%", "15 a day", "directional"):
        assert needle in c["text"], (needle, c["text"])
    unsaid = dr.three_counts(rows, dr.drive_decisions(rows, feats, PAPER))
    assert unsaid["settings"] is None and "settings not stated" in unsaid["text"]


def test_an_ungraded_row_was_swept_as_a_window():
    """A row the grader could not score (UNKNOWN) is a row and not a window: the sweep is over the graded rows, as the review's own
    streams are (the ten sessions: 856 rows, 850 graded, 40 windows, not 41)."""
    rows, feats = _stream([(at(D, 9, 40), 0.004, "veto", {"graded": False}), (at(D, 11, 0), 0.0075, "veto")])
    c = dr.three_counts(rows, dr.drive_decisions(rows, feats, PAPER), rule=PAPER)
    assert (c["rows"], c["graded_rows"], c["decisions"], c["graded_decisions"]) == (2, 1, 2, 1)
    assert c["windows_all_rows"] == 1 and c["windows_decision_rows"] == 1


def test_the_window_count_disagreed_with_the_reviews_own_stream_count():
    """The windows beside the decisions are the windows the review already prints (`StreamStats.independent_n`), not a second
    definition."""
    rows, feats = _ten_sessions()
    stats = er.stream_stats("opening_drive", "what_if", DRIVE, rows)
    c = dr.three_counts(rows, dr.drive_decisions(rows, feats, PAPER), rule=PAPER)
    assert c["windows_all_rows"] == stats.independent_n == 40 and c["graded_rows"] == stats.graded == 850


def test_the_decision_view_called_the_shared_sweeper_directly():
    """No review module calls `tbot.learning.shadow.independent_rows` itself: the order of a tie must be the total one
    (`tests/test_the_desk_streams_were_pooled.py`). This module goes through `independent_rows_in_total_order`."""
    tree = ast.parse(MODULE.read_text())
    called = {n.func.id if isinstance(n.func, ast.Name) else n.func.attr for n in ast.walk(tree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name | ast.Attribute)}
    assert "independent_rows" not in called
    assert "independent_rows_in_total_order" in called


# ================================================================================================ read only, and the real loaders
FORBIDDEN_IMPORTS = ("sqlite3", "os", "shutil", "tempfile", "pathlib", "subprocess", "socket", "urllib", "http", "requests",
                     "httpx", "glob", "io", "builtins")
FORBIDDEN_CALLS = {"open", "write", "write_text", "write_bytes", "execute", "executemany", "executescript", "commit", "mkdir",
                   "unlink", "rename", "remove", "rmtree", "truncate", "touch", "makedirs", "dump", "connect", "print"}


def _imports(path: pathlib.Path) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.extend((a.name, node.lineno) for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append((node.module, node.lineno))
            out.extend((f"{node.module}.{a.name}", node.lineno) for a in node.names)
    return out


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def test_the_decision_view_wrote_a_row_a_file_or_a_setting(monkeypatch):
    """Read only. The tree: no module that opens a file or a database, no call that writes, nothing that prints. The run: with
    `open`, `io.open`, `os.open` and `sqlite3.connect` made to fail, every function still answers."""
    for name, line in _imports(MODULE):
        assert not any(_under(name, f) for f in FORBIDDEN_IMPORTS), f"decision_rows.py:{line} imports {name}"
    tree = ast.parse(MODULE.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
            assert called not in FORBIDDEN_CALLS, f"decision_rows.py:{node.lineno} calls {called}"

    def refuse(*a, **k):
        raise AssertionError("the decision view opened a file or a database")

    rows, feats = _ten_sessions()
    mrows, mfeats = _macd()
    with monkeypatch.context() as patched:           # undone before the fixtures' own teardown, which opens files
        patched.setattr(builtins, "open", refuse)
        patched.setattr(io, "open", refuse)
        patched.setattr(os, "open", refuse)
        patched.setattr(sqlite3, "connect", refuse)
        decisions = dr.drive_decisions(rows, feats, PAPER)
        counts = dr.three_counts(rows, decisions, rule=PAPER)
        macd_decisions = dr.macd_rsi_decisions(mrows, mfeats)
    assert len(decisions) == 67
    assert counts["windows_decision_rows"] == 21
    assert len(macd_decisions) == 5


def test_the_real_loaders_output_was_not_what_the_replay_reads(tmp_path):
    """The rows and the features come from the REAL writer and the REAL loaders, through a connection opened read only on a ledger of
    the real schema; the file is not touched by the read (its bytes and its folder are the same afterwards)."""
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    spec = [(at(D, 9, 40), 0.0040, "agrees", True), (at(D, 9, 41), 0.0042, "agrees", True), (at(D, 9, 47), 0.0062, "agrees", False),
            (at(D, 11, 0), 0.0100, "veto", True)]
    for k, (when, move, kind, graded) in enumerate(spec):
        occ = f"TSLA261204C{400000 + k:08d}"
        assert record_shadow_candidate(
            conn, cycle_at=when, market_date=when.astimezone(ET).date(), rank=1, occ_symbol=occ, root="TSLA", right="C",
            strike=400.0, expiry=dt.date(2026, 12, 4), dte=10, entry_price=1.3, bid=1.1, ask=1.3, mid=1.2, delta=0.3, gamma=0.01,
            theta=-0.5, vega=0.1, iv=0.5, spot=385.0, spot_source="t", signal=DRIVE, confidence=0.1, hold_hours=1.0,
            risk_allowed=False, refusing_rule="CONFIDENCE", quantity=1, resolve_after=when + dt.timedelta(hours=1),
            features={"od_move": move, "od_why": _why(move, kind), "od_in_window": True})
        if graded:
            rid = conn.execute("SELECT id FROM shadow_prediction WHERE occ_symbol = ?", (occ,)).fetchone()[0]
            assert resolve_prediction(conn, rid, exit_at=when + dt.timedelta(hours=1), exit_price=1.0, exit_source="book",
                                      pnl_dollars=-10.0, pnl_pct=-0.1, resolution="LOSS")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.commit()
    conn.close()
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    folder = sorted(p.name for p in tmp_path.iterdir())
    ro = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    ro.execute("PRAGMA query_only=ON")
    rows = load_shadow_predictions(ro)
    feats = load_decision_features(ro, DRIVE)
    decisions = dr.drive_decisions(rows, feats, PAPER)
    counts = dr.three_counts(rows, decisions, rule=PAPER)
    ro.close()
    # 09:40 fires; 09:41 is inside the gap; 09:47 is 0.0062 against 0.0040 = 0.0022 further on a chart that agrees: a fire; 11:00 fires
    assert [d.first.occ_symbol[-2:] for d in decisions] == ["00", "02", "03"]
    assert (counts["rows"], counts["graded_rows"], counts["decisions"], counts["graded_decisions"]) == (4, 3, 3, 2)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == folder


# ================================================================================================ the import guard
IMPORT_FORBIDDEN = ("tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.broker", "tbot.capital", "tbot.money", "tbot.app",
                    "tbot.web", "tbot.storage.config_sync", "tbot.storage.config_table", "tbot.ops", "tbot.llm", "tbot.agents",
                    "tbot.shadow_learning.compute", "tbot.compute", "tbot.data")
LIVE_ORDER_PATH = ("tbot.engine", "tbot.risk", "tbot.paper_trading", "tbot.broker", "tbot.capital", "tbot.money", "tbot.app",
                   "tbot.web", "tbot.compute", "tbot.shadow_learning.compute")
NAME = "tbot.research.decision_rows"


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(SRC.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def test_the_decision_view_reached_the_live_desk():
    """The module imports nothing of the order path, the settings writers or the drive itself (the reason its rule is a copy), and
    nothing of the order path imports it, directly or through any chain of imports."""
    for name, line in _imports(MODULE):
        assert not any(_under(name, f) for f in IMPORT_FORBIDDEN), f"decision_rows.py:{line} imports {name}"
    graph: dict[str, set[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        graph[_module_name(path)] = {m for m, _ in _imports(path) if m.startswith("tbot")}
    assert NAME in graph

    def reaches(start: str) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for nxt in graph.get(cur, ()):
                if _under(nxt, NAME):
                    return True
                stack.append(nxt)
        return False

    offenders = [name for name in graph if any(_under(name, p) for p in LIVE_ORDER_PATH) and reaches(name)]
    assert not offenders, offenders


# ================================================================================================ fix round of the review (25 Nov 2026)
def test_the_three_counts_pooled_two_streams_into_one_figure():
    """`three_counts` is the function the review will print. The two replays refuse a mix of streams (F13: the plain and the mirror
    rows of the desk were pooled and gave two answers); the figure that sums the rows must refuse it too, and not return windows over
    the pooled list (the independent verifier's probe: 4 rows of two streams gave 3 windows and no error)."""
    drive, dfeats = _stream([(at(D, 9, 40), 0.004, "veto")])
    arm, afeats = _stream([(at(D, 9, 50), 0.0075, "veto", {"signal": "opening_drive_arm_N0"})])
    decisions = dr.drive_decisions(drive, dfeats, PAPER)
    with pytest.raises(dr.MixedStreams):
        dr.three_counts(drive + arm, decisions, rule=PAPER, features=dfeats | afeats)
    assert dr.three_counts(drive, decisions, rule=PAPER, features=dfeats)["rows"] == 1


def test_rows_per_decision_counted_rows_the_replay_could_not_place():
    """A row with a naive stamp is no decision and is left out of the replay; the ratio of rows to decisions must leave it out of the
    numerator too: 4 such rows gave 6.0 where the rows the replay read give 2.0."""
    rows, feats = _stream([(at(D, 9, 40), 0.004, "veto"), (at(D, 9, 50), 0.0045, "veto")])
    for k in range(4):
        rows.append(prediction(at=dt.datetime(2026, 11, 24, 15, k), occ=f"TSLA261204C0099990{k}", signal=DRIVE, risk_allowed=False,
                               resolution="WIN", rid=90 + k))
    decisions = dr.drive_decisions(rows, feats, PAPER)
    assert _ids(decisions) == [1]
    counts = dr.three_counts(rows, decisions, rule=PAPER)
    assert counts["rows"] == 6 and counts["unplaced_rows"] == 4
    assert counts["rows_per_decision"] == 2.0, "the rows the replay could not place were counted into the ratio"
    assert "2 rows to a decision" in counts["text"]


def test_rows_replayed_as_a_chart_that_did_not_agree_were_counted_in_no_figure():
    """A drive row stored before the drive kept its sentence has a move and no chart verdict; the replay reads it as "the chart did
    not agree" (the strict change), so the count of decisions can be too low. The figure has to say how many rows that is, as it says
    how many rows had no move: with the chart read as agreeing on all of them the count was 69 where it printed 67."""
    rows, feats = _stream([(at(D, 9, 40), 0.004, "veto"),
                           (at(D, 9, 50), 0.0045, None),          # a move and no stored sentence
                           (at(D, 10, 0), None, None),            # no move at all: counted as unread, not here
                           (at(D, 10, 10), 0.0075, "agrees")])
    counts = dr.three_counts(rows, dr.drive_decisions(rows, feats, PAPER), rule=PAPER, features=feats)
    assert counts["rows_without_chart_sentence"] == 1 and counts["rows_without_reading"] == 1
    assert "1 rows had a stored move but no stored chart sentence" in counts["text"]
    assert "strict change" in counts["text"] and "too low" in counts["text"]
    # nothing asked, nothing said: unknown is not zero
    assert dr.three_counts(rows, dr.drive_decisions(rows, feats, PAPER), rule=PAPER)["rows_without_chart_sentence"] is None
    # a drive whose rows all carry a sentence says nothing about it
    full, ffeats = _stream([(at(D, 9, 40), 0.004, "veto"), (at(D, 10, 10), 0.0075, "agrees")])
    clean = dr.three_counts(full, dr.drive_decisions(full, ffeats, PAPER), rule=PAPER, features=ffeats)
    assert clean["rows_without_chart_sentence"] == 0 and "chart sentence" not in clean["text"]
    # the signal bars of macd_rsi have no chart sentence: not applicable
    mrows, mfeats = _macd()
    assert dr.three_counts(mrows, dr.macd_rsi_decisions(mrows, mfeats), features=mfeats)["rows_without_chart_sentence"] is None


def test_the_59_rows_with_a_move_and_no_stored_sentence_were_not_in_the_figure():
    """The ten sessions of 11 to 24 Nov: 59 rows (11 and 12 Nov, before the drive kept its sentence) have a move and no sentence. They
    were replayed as "the chart did not agree" and the figure printed 0 unread."""
    rows, feats = _ten_sessions()
    counts = dr.three_counts(rows, dr.drive_decisions(rows, feats, PAPER), rule=PAPER, features=feats)
    assert counts["rows_without_reading"] == 0
    assert counts["rows_without_chart_sentence"] == 59
    assert "59 rows had a stored move but no stored chart sentence" in counts["text"]
