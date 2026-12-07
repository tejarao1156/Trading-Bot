"""Support for the gap-max practice-copy tests (7 Dec 2026). Nothing here imports the module under test at import time (each helper imports it when called),
so a test of a name that does not exist fails by itself and the file still collects. No network, no file outside ``tmp_path``, no read of the live data folder."""
from __future__ import annotations

import datetime as dt

from tbot.market_calendar import ET
from tests import _evening_arms_support as S

D7 = dt.date(2026, 12, 7)
"""Mon 7 Dec 2026: a full session, the first day the practice copy counts."""
OPEN7 = dt.datetime(2026, 12, 7, 9, 30, tzinfo=ET)
CLOSE7 = dt.datetime(2026, 12, 7, 16, 0, tzinfo=ET)


def gm():
    import tbot.research.gap_max_shadow as module

    return module


def at(hhmm: str, day: dt.date = D7) -> dt.datetime:
    return S.at(hhmm, day)


def series(k: int, xs, *, lag_s: float = 40.0, rsis=None, atrs=None, closes=None, late: dict | None = None):
    """A ``HistSeries`` of explicit points: bar ``j`` ends at 09:30 + (j + 1) k minutes and is known ``lag_s`` later (``late[j]``: its own lag). ``None`` in ``xs`` is an unknown histogram."""
    m = gm()
    pts = []
    for j, h in enumerate(xs):
        end = OPEN7 + dt.timedelta(minutes=(j + 1) * k)
        known = end + dt.timedelta(seconds=(late or {}).get(j, lag_s))
        pts.append(m.SeriesPoint(j, end, known, h, None if rsis is None else rsis[j], None if atrs is None else atrs[j],
                                 100.0 + j if closes is None else closes[j]))
    return m.HistSeries.from_points(k, pts)


def lot(**kw):
    kw.setdefault("day", D7)
    kw.setdefault("opened", "10:20")
    kw.setdefault("closed", "15:41")
    return S.lot(**kw)


def flat_path(bid=8.00, start="10:21", end="15:45"):
    return S.minutes(start, end, lambda i: bid, day=D7)


def path_from(*segments):
    """``(start, end, bid)`` segments of one fresh reading a minute, joined (a later segment replaces an earlier one at the same minute)."""
    out: dict = {}
    for start, end, bid in segments:
        for p in S.minutes(start, end, lambda i, b=bid: b, day=D7):
            out[p.at] = p
    return tuple(out[k] for k in sorted(out))
