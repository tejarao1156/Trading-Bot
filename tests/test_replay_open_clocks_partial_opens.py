"""O-A-FOLLOW: a PARTIAL ``--opens`` file must not produce a verdict.

``--opens`` is the only provenance that leaves the sample unselected, because the
operator supplies it for a session whether or not the drive fired. A file that
covers only SOME of the recorded sessions breaks that: the sessions left out have
no official open, are dropped from the clocks, and the 30 that remain are
whichever the operator chose to list. Every one of them is tagged "opens file",
so ``is_selected`` calls the sample clean and the run printed a positive verdict
at 30 or more windows on a sample that was chosen by omission.

A partial file is refused: the dates it lacks are named, the exit code is
non-zero and no verdict (and no per-clock rule check) is printed.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path

from tbot.market_calendar import ET

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "replay_open_clocks.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("replay_open_clocks_partial", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["replay_open_clocks_partial"] = mod
    spec.loader.exec_module(mod)
    return mod


rc = _load_script()

PUT = "TSLA261002P00335000"
FIRST = dt.date(2026, 9, 1)
SESSIONS = 30


def _day(i: int) -> dt.date:
    return FIRST + dt.timedelta(days=i)


def _trade(i: int, clock: str):
    leg = rc.Leg
    return rc.Trade(
        day=_day(i), clock=clock, direction="down", move=-0.01, official_open=100.0,
        underlying=99.0, symbol=PUT, delta=-0.3, ask=1.02, bid=1.00, budget=200.0,
        entered_at=dt.datetime.combine(_day(i), dt.time(9, 31, 5), tzinfo=ET),
        base={h: leg(5.0 + (i % 3) if h == 45 else 1.0, 1.0) for h in rc.HOLDS_MIN},
        pess={h: leg(1.0, 1.0) for h in rc.HOLDS_MIN},
        open_source=rc.OPEN_FROM_FILE)


def _thirty_good_sessions():
    """Thirty good sessions at every clock, every open tagged as from the opens file."""
    trades = [_trade(i, c) for c in rc.CLOCKS for i in range(SESSIONS)]
    results = [rc.ClockResult(t.day, t.clock, rc.STATUS_TRADED, t) for t in trades]
    return rc.Replay(results=results, days_on_disk=SESSIONS,
                     days_replayed=[_day(i) for i in range(SESSIONS)],
                     days_without_snapshots=[], foreign_snapshots=0, undated_snapshots=0,
                     unreadable_files=0, open_sources=rc.Counter(rc.OPEN_FROM_FILE
                                                                 for _ in trades),
                     sensitivity=[], notes=[], cfg=rc.rule_config())


def _run(tmp_path, monkeypatch, capsys, opens: dict | str | None):
    monkeypatch.setattr(rc, "replay_sessions", lambda *a, **k: _thirty_good_sessions())
    (tmp_path / "pq").mkdir(exist_ok=True)
    monkeypatch.setattr(rc, "book_dates_on_disk", lambda _p: [_day(0)])
    args = ["--parquet", str(tmp_path / "pq"), "--sqlite", str(tmp_path / "none.sqlite3")]
    if opens is not None:
        path = tmp_path / "opens.json"
        path.write_text(opens if isinstance(opens, str) else json.dumps(opens))
        args += ["--opens", str(path)]
    code = rc.main(args)
    return code, capsys.readouterr().out


def _opens_for(days: list[dt.date]) -> dict[str, float]:
    return {d.isoformat(): 100.0 for d in days}


def test_a_partial_opens_file_printed_a_positive_verdict(tmp_path, monkeypatch, capsys):
    every = [_day(i) for i in range(SESSIONS)]
    left_out = [every[3], every[17]]
    partial = [d for d in every if d not in left_out]

    code, out = _run(tmp_path, monkeypatch, capsys, _opens_for(partial))
    assert code != 0, "a partial opens file exited zero"
    assert code == rc.PARTIAL_OPENS_EXIT not in (0, rc.INSUFFICIENT_EXIT, rc.SELECTED_EXIT)
    # it says which dates are missing, every one of them and no date that is present
    for d in left_out:
        assert d.isoformat() in out
    assert every[0].isoformat() not in out
    assert "REFUSED" in out and "--opens" in out
    # and prints no verdict at all: neither the banner nor a per-clock rule check
    assert "VERDICT" not in out
    assert "rule satisfied" not in out and "rule check" not in out


def test_a_complete_opens_file_still_reaches_its_verdict(tmp_path, monkeypatch, capsys):
    """The control: the refusal is about the missing dates, not about --opens."""
    every = [_day(i) for i in range(SESSIONS)]
    code, out = _run(tmp_path, monkeypatch, capsys, _opens_for(every))
    assert code == 0
    assert "VERDICT: every clock" in out and "rule satisfied" in out


def test_an_opens_file_with_an_unusable_entry_counts_that_date_as_missing(
        tmp_path, monkeypatch, capsys):
    every = [_day(i) for i in range(SESSIONS)]
    opens = _opens_for(every)
    opens[every[5].isoformat()] = 0                   # present, but not a usable open
    code, out = _run(tmp_path, monkeypatch, capsys, opens)
    assert code == rc.PARTIAL_OPENS_EXIT
    assert every[5].isoformat() in out and "rule satisfied" not in out


def test_an_unreadable_opens_file_is_a_partial_one(tmp_path, monkeypatch, capsys):
    code, out = _run(tmp_path, monkeypatch, capsys, "{not json")
    assert code == rc.PARTIAL_OPENS_EXIT
    assert "rule satisfied" not in out and "VERDICT: every clock" not in out


def test_without_an_opens_file_the_run_is_what_it_was(tmp_path, monkeypatch, capsys):
    """No --opens at all is the old behaviour (here: selected opens -> unchanged path)."""
    monkeypatch.setattr(rc, "replay_sessions", lambda *a, **k: _thirty_good_sessions())
    monkeypatch.setattr(rc, "book_dates_on_disk", lambda _p: [_day(0)])
    (tmp_path / "pq").mkdir()
    code = rc.main(["--parquet", str(tmp_path / "pq"),
                    "--sqlite", str(tmp_path / "none.sqlite3")])
    assert code == 0                                  # the stub's opens are tagged as from a file
    assert "PARTIAL" not in capsys.readouterr().out
