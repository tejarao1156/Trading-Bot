"""Support for the evening-table tests (W3, 27 Nov 2026): the five real lots of 27 Nov, and a builder of synthetic lots.

Nothing here imports the module under test at import time: each helper imports it when called, so a test of a module that does not
exist fails by itself (and the file still collects). No network, no file outside ``tmp_path``, no write to the real data folder.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
from collections.abc import Sequence

from tbot.market_calendar import ET

FIXTURE = pathlib.Path(__file__).resolve().parent / "fixtures" / "evening_arms_2026_11_27.json"
STARTS = pathlib.Path(__file__).resolve().parent / "fixtures" / "process_starts_2026_11_17_to_27.json"
MON = dt.date(2026, 11, 30)
"""A full session (16:00 close, same-day sale at 15:40) after RL's Mon 30 Nov 09:30 row of the dials table (stop 10% with the second reading and a hard line of
15%, floor arm 10% level 5%, the first entry at 20 minutes). A lot of MON reads that row by its entry instant: ``friday_dials()`` is the row before it."""
HALF = dt.date(2026, 11, 27)


def ea():
    import tbot.research.evening_arms as module

    return module


def friday_dials():
    """The grader's row of Fri 27 Nov 06:32:42 ET: the rules in force before the sibling build RL's Monday row (stop 10%, ONE reading, no cutoff). A lot of MON
    reads RL's Monday row (second reading on, hard line 15%, first entry at 20 minutes) by its own entry instant; a test that needs the rules before it hands
    this row to ``lot(dials=...)``."""
    from tbot.research.what_if_ladder import LONG_TERM_LADDER, dials_at

    dials = dials_at(LONG_TERM_LADDER, dt.datetime(2026, 11, 27, 10, 0, tzinfo=ET))
    assert dials is not None and dials.values["long_term_stop_second_reading"] is False and dials.values["long_term_first_entry_min"] == 1.0
    return dials


def at(hhmm: str, day: dt.date = MON) -> dt.datetime:
    h, m, *rest = (int(x) for x in hhmm.split(":"))
    return dt.datetime(day.year, day.month, day.day, h, m, rest[0] if rest else 0, tzinfo=ET)


def points(*items, age: float = 3.0, carried=None, day: dt.date = MON):
    """``(HH:MM[:SS], bid)`` -> path points."""
    import tbot.research.stop_pair as sp

    return tuple(sp.PathPoint(at(t, day), bid, age, carried) for t, bid in items)


def minutes(start: str, end: str, fn, *, day: dt.date = MON):
    """One fresh reading a minute from ``start`` to ``end`` inclusive; ``fn(i)`` is the bid of the i-th reading."""
    import tbot.research.stop_pair as sp

    t, stop, out, i = at(start, day), at(end, day), [], 0
    while t <= stop:
        out.append(sp.PathPoint(t, round(fn(i), 2), 3.0, None))
        t += dt.timedelta(minutes=1)
        i += 1
    return tuple(out)


def flat(bid: float, start: str = "10:01", end: str = "15:45", day: dt.date = MON):
    return minutes(start, end, lambda i: bid, day=day)


def lot(*, held=(), after=(), paid=8.00, opened="10:00", closed="10:30", decided=None, net=-120.0, fees=0.13, reason="long_term_stop",
        detail=None, qty=1, day: dt.date = MON, occ="TSLA261218C00420000", spots=None, delta=0.30, entry_spot=390.0, entry_bid=None,
        restarts=(), dials="auto", path_why=None, closed_at=None, modelled=False):
    """One synthetic closed lot. ``dials="auto"`` reads the grader's table at the entry instant, as the script does."""
    m = ea()
    opened_at = at(opened, day)
    if dials == "auto":
        from tbot.research.what_if_ladder import LONG_TERM_LADDER, dials_at

        dials = dials_at(LONG_TERM_LADDER, opened_at)
    return m.ArmLot(
        day=day, occ_symbol=occ, quantity=qty, opened_at=opened_at, closed_at=closed_at or at(closed, day), paid=paid,
        exit_price=round(paid * 0.9, 2), net=net, fees=fees, reason=reason, detail=detail,
        decided_at=at(decided, day) if decided else opened_at - dt.timedelta(seconds=5), held=tuple(held), continuation=tuple(after),
        spots=dict(spots or {}), entry_spot=entry_spot, entry_delta=delta, entry_bid=paid - 0.30 if entry_bid is None else entry_bid,
        dials=dials, restarts=tuple(restarts), path_why=path_why, modelled=modelled)


def _p(raw: str) -> dt.datetime:
    return dt.datetime.fromisoformat(raw)


def fixture() -> dict:
    return json.loads(FIXTURE.read_text())


def fixture_lots(day_dials: bool = True):
    """The five real lots of Fri 27 Nov 2026 as :class:`ArmLot` (held reads, the book after the exit, the entry record, the cycle spots)."""
    import tbot.research.stop_pair as sp
    from tbot.research.what_if_ladder import LONG_TERM_LADDER, dials_at

    m = ea()
    data = fixture()
    out = []
    spots_by_cycle = m.cycle_spots_from_rows([
        m.ChainRow(_p(r["snapshot_ts"]), _p(r["recorded_at"]), r["spot"], r["data_age_s"], bool(r["age_is_measured"]))
        for r in data["chain_summary"] if r.get("session_phase") == "session"])
    for raw in data["lots"]:
        held = tuple(sp.PathPoint(_p(a), b, g) for a, b, g in raw["held"])
        after = tuple(sp.PathPoint(_p(a), b, g, c) for a, b, g, c, _ in raw["continuation"])
        spots = {p.at: spots_by_cycle(p.at) for p in held}
        spots = {k: v for k, v in spots.items() if v is not None}
        spots.update({_p(a): s for a, _b, _g, _c, s in raw["continuation"] if s is not None})
        opened = _p(raw["opened_at"])
        out.append(m.ArmLot(
            day=HALF, occ_symbol=raw["occ_symbol"], quantity=raw["quantity"], opened_at=opened, closed_at=_p(raw["closed_at"]),
            paid=raw["paid"], exit_price=raw["exit_price"], net=raw["net"], fees=raw["fees"], reason=raw["reason"], detail=raw["detail"],
            decided_at=_p(raw["decided_at"]) if raw["decided_at"] else None, held=held, continuation=after, spots=spots,
            entry_spot=raw["entry"]["spot"], entry_delta=raw["entry"]["delta"], entry_bid=raw["entry"]["bid"],
            dials=dials_at(LONG_TERM_LADDER, opened) if day_dials else None))
    return out


def starts() -> list[dt.datetime]:
    return [_p(s) for s in json.loads(STARTS.read_text())]


def rows_of(lots: Sequence, **kw):
    m = ea()
    return [m.evaluate_lot(x, **kw) for x in lots]
