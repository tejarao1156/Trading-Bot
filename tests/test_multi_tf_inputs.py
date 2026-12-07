"""G-B of the Monday build (6 Dec 2026): the data inputs of the multi-timeframe rule.

Two things are tested here: the loader of the 20 most recent COMPLETE prior sessions
(point in time, from the bar files) and the pure D2 label (the volatility tercile) with
its checks. Each test is named after the mistake it guards (review R1-data of 6 Dec 2026).

The bar files are written into a temporary folder through the bar book's own writers, so
the shape is the shape the bot writes. The closes are synthetic and calendar-true. No real
payload is fetched and no network is used.
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
import math
import os
import random
import shutil
import stat
from pathlib import Path

import numpy as np
import pytest

from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.paper_trading.data import multi_tf_inputs as mi
from tbot.storage.bar_book import BarBook

SRC = Path(__file__).resolve().parents[1] / "src" / "tbot"
MODULE = SRC / "paper_trading" / "data" / "multi_tf_inputs.py"

NOW = dt.datetime(2026, 12, 7, 9, 50, tzinfo=ET)      # Monday, the rule's first minute
TODAY = dt.date(2026, 12, 7)


# ------------------------------------------------------------------ helpers
def _sessions_before(day: dt.date, n: int) -> list[dt.date]:
    """The ``n`` exchange sessions before ``day``, newest first (test-side calendar walk)."""
    out: list[dt.date] = []
    d = day
    while len(out) < n:
        d -= dt.timedelta(days=1)
        if session_for(d) is not None:
            out.append(d)
    return out


def _write_session(book: BarBook, day: dt.date, *, skip=(), final_at=None,
                   base: float = 400.0, versions: int = 1) -> None:
    """Write one session's final 1-minute bars the way the bot writes them.

    ``skip`` is a set of minute offsets from the open that are not written.
    ``final_at`` is the cycle clock at which every bar was served as final (default: one
    minute after the close).
    """
    s = session_for(day)
    assert s is not None
    fa = final_at or (s.close + dt.timedelta(minutes=1))
    for k in range(s.minutes):
        if k in skip:
            continue
        ts = s.open + dt.timedelta(minutes=k)
        px = base + 0.01 * k
        for v in range(versions):
            bar = Bar(ts=ts, open=px, high=px + 0.5, low=px - 0.5, close=px + 0.1 * v,
                      volume=1000.0 + v)
            book.record_versions(symbol="TSLA", source="webull", endpoint="api.webull.com",
                                 delay_minutes=0.0, bars=[bar], first_seen=fa, at=fa)
            book.record_final(symbol="TSLA", source="webull", endpoint="api.webull.com",
                              delay_minutes=0.0, bar=bar, final_at=fa, confirmed_by=fa)


@pytest.fixture(scope="module")
def base_dir(tmp_path_factory) -> Path:
    """24 complete sessions before Mon 7 Dec 2026, written once (the slow part)."""
    root = tmp_path_factory.mktemp("multi_tf_base")
    book = BarBook(root)
    for i, day in enumerate(_sessions_before(TODAY, 24)):
        _write_session(book, day, base=380.0 + i)
    return root


@pytest.fixture
def data_dir(base_dir, tmp_path) -> Path:
    dest = tmp_path / "data"
    shutil.copytree(base_dir, dest)
    return dest


def _loader(data_dir: Path) -> mi.PriorSessionLoader:
    return mi.PriorSessionLoader(BarBook(data_dir))


def _rewrite(data_dir: Path, day: dt.date, **kw) -> None:
    (data_dir / "bars" / f"webull-{day.isoformat()}.jsonl").unlink()
    _write_session(BarBook(data_dir), day, **kw)


# --------------------------------------------------------------- the loader
def test_the_loader_returns_the_twenty_most_recent_complete_prior_sessions(data_dir):
    got = _loader(data_dir).prior_sessions(NOW)
    assert got.enough_usable and got.usable_reason is None
    assert got.enough_first20 and got.first20_reason is None
    assert [s.day for s in got.usable] == sorted(_sessions_before(TODAY, 20))
    assert got.usable[0].day < got.usable[-1].day, "oldest first"
    assert all(s.missing_minutes == 0 for s in got.usable)
    assert got.today == TODAY
    for s in got.usable:
        assert all(isinstance(b, Bar) for b in s.bars)
        assert [b.ts for b in s.bars] == sorted(b.ts for b in s.bars)
        assert s.bars[0].ts == session_for(s.day).open


def test_a_session_with_a_hole_was_given_to_the_rule(data_dir):
    """F2-d: a session with more than 10 missing minutes is skipped and named, and the
    twentieth session older than it takes its place."""
    holey = _sessions_before(TODAY, 1)[0]                   # Fri 4 Dec, like the real file
    _rewrite(data_dir, holey, skip=set(range(336, 380)))    # 44 minutes missing
    got = _loader(data_dir).prior_sessions(NOW)
    assert got.enough_usable
    assert holey not in [s.day for s in got.usable]
    assert [s.day for s in got.usable] == sorted(_sessions_before(TODAY, 21)[1:])
    skipped = {x.day: x.reason for x in got.skipped_usable}
    assert holey in skipped and "44" in skipped[holey]


def test_ten_missing_minutes_is_complete_and_eleven_is_not(data_dir):
    ten, eleven = _sessions_before(TODAY, 3)[1:]
    _rewrite(data_dir, ten, skip=set(range(100, 110)))
    _rewrite(data_dir, eleven, skip=set(range(100, 111)))
    got = _loader(data_dir).prior_sessions(NOW)
    days = [s.day for s in got.usable]
    assert ten in days and eleven not in days
    assert next(s for s in got.usable if s.day == ten).missing_minutes == 10
    assert eleven in [x.day for x in got.skipped_usable]


def test_a_session_without_its_0930_bar_was_given_to_the_rule(data_dir):
    day = _sessions_before(TODAY, 2)[1]
    _rewrite(data_dir, day, skip={0})                        # one minute missing: the open
    got = _loader(data_dir).prior_sessions(NOW)
    assert day not in [s.day for s in got.usable]
    why = {x.day: x.reason for x in got.skipped_usable}[day]
    assert "09:30" in why


def test_a_half_day_session_was_called_incomplete(data_dir):
    """Fri 27 Nov 2026 closes at 13:00: 210 minutes. Read against 390 it has 180 missing."""
    half = dt.date(2026, 11, 27)
    assert session_for(half).minutes == 210
    got = _loader(data_dir).prior_sessions(NOW)
    sess = next(s for s in got.usable if s.day == half)
    assert len(sess.bars) == 210 and sess.expected_minutes == 210
    assert sess.missing_minutes == 0
    # and a half day with a real hole is skipped by the same rule
    _rewrite(data_dir, half, skip=set(range(50, 62)))        # 12 missing of 210
    got = _loader(data_dir).prior_sessions(NOW)
    assert half not in [s.day for s in got.usable]


def test_a_session_with_no_file_was_dropped_without_a_word(data_dir):
    day = _sessions_before(TODAY, 5)[4]
    (data_dir / "bars" / f"webull-{day.isoformat()}.jsonl").unlink()
    got = _loader(data_dir).prior_sessions(NOW)
    assert day not in [s.day for s in got.usable]
    why = {x.day: x.reason for x in got.skipped_usable}[day]
    assert "no final bars" in why


def test_the_prior_sessions_were_read_from_a_later_version(data_dir):
    """A version whose final_at is after ``now`` was not available then. The loader returns
    the newest version that was, never the later one."""
    day = _sessions_before(TODAY, 1)[0]
    s = session_for(day)
    ts = s.open + dt.timedelta(minutes=30)
    book = BarBook(data_dir)
    late = NOW + dt.timedelta(hours=3)
    revised = Bar(ts=ts, open=1.0, high=2.0, low=0.5, close=777.0, volume=5.0)
    book.record_versions(symbol="TSLA", source="webull", endpoint="api.webull.com",
                         delay_minutes=0.0, bars=[revised],
                         first_seen=late, at=late)
    book.record_final(symbol="TSLA", source="webull", endpoint="api.webull.com",
                      delay_minutes=0.0, bar=revised, final_at=late, confirmed_by=late)
    before = _loader(data_dir).prior_sessions(NOW)
    bar_then = next(b for b in next(x for x in before.usable if x.day == day).bars
                    if b.ts == ts)
    assert bar_then.close != 777.0
    after = _loader(data_dir).prior_sessions(late + dt.timedelta(minutes=1))
    bar_later = next(b for b in next(x for x in after.usable if x.day == day).bars
                     if b.ts == ts)
    assert bar_later.close == 777.0, "the same read at the later clock sees the revision"


def test_a_session_final_only_after_now_was_not_given_to_the_rule(data_dir):
    day = _sessions_before(TODAY, 1)[0]
    late = NOW + dt.timedelta(hours=2)
    _rewrite(data_dir, day, final_at=late)
    got = _loader(data_dir).prior_sessions(NOW)
    assert day not in [s.day for s in got.usable]
    assert day in [x.day for x in got.skipped_usable]


def test_the_session_was_read_on_the_utc_date(data_dir):
    """After 19:00 ET the UTC date is already tomorrow. At 20:30 ET on Fri 4 Dec the
    market date is Dec 4: the session of Dec 4 is today, not a prior session."""
    dec4 = dt.date(2026, 12, 4)
    late_evening = dt.datetime(2026, 12, 4, 20, 30, tzinfo=ET)
    assert late_evening.astimezone(dt.UTC).date() == dt.date(2026, 12, 5)
    got = _loader(data_dir).prior_sessions(late_evening)
    assert got.today == dec4
    assert dec4 not in [s.day for s in got.usable]
    assert got.usable[-1].day == dt.date(2026, 12, 3)
    # the same instant given in UTC gives the same answer
    got_utc = _loader(data_dir).prior_sessions(late_evening.astimezone(dt.UTC))
    assert got_utc.today == dec4 and [s.day for s in got_utc.usable] == \
        [s.day for s in got.usable]


def test_a_naive_clock_is_an_error_not_a_guess(data_dir):
    with pytest.raises(ValueError):
        _loader(data_dir).prior_sessions(dt.datetime(2026, 12, 7, 9, 50))


def test_fewer_than_twenty_complete_sessions_say_so(tmp_path):
    book = BarBook(tmp_path)
    for day in _sessions_before(TODAY, 12):
        _write_session(book, day)
    got = _loader(tmp_path).prior_sessions(NOW)
    assert not got.enough_usable
    assert len(got.usable) == 12
    assert "12" in got.usable_reason and "20" in got.usable_reason


def test_an_empty_folder_is_not_enough_and_not_a_crash(tmp_path):
    got = _loader(tmp_path).prior_sessions(NOW)
    assert not got.enough_usable and got.usable == () and got.usable_reason
    assert not got.enough_first20 and got.first20 == () and got.first20_reason


def test_a_bar_with_an_unreadable_price_was_counted_as_a_minute(data_dir):
    """A file row with a null high or low (a nan when it was written) is not a minute."""
    day = _sessions_before(TODAY, 1)[0]
    s = session_for(day)
    ts = s.open + dt.timedelta(minutes=60)
    book = BarBook(data_dir)
    fa = s.close + dt.timedelta(hours=3)                       # a later version of that minute
    bad = Bar(ts=ts, open=5.0, high=5.0, low=float("nan"), close=5.0, volume=1.0)
    book.record_versions(symbol="TSLA", source="webull", endpoint="api.webull.com",
                         delay_minutes=0.0, bars=[bad], first_seen=fa, at=fa)
    book.record_final(symbol="TSLA", source="webull", endpoint="api.webull.com",
                      delay_minutes=0.0, bar=bad, final_at=fa, confirmed_by=fa)
    got = _loader(data_dir).prior_sessions(fa + dt.timedelta(days=1))
    sess = next(x for x in got.usable if x.day == day)
    assert sess.missing_minutes == 1 and len(sess.bars) == 389
    assert ts not in [b.ts for b in sess.bars]


def test_a_bar_outside_the_session_was_kept(data_dir):
    """A pre-market or after-hours bar is not a regular-session bar."""
    day = _sessions_before(TODAY, 1)[0]
    s = session_for(day)
    book = BarBook(data_dir)
    fa = s.close + dt.timedelta(hours=3)
    for ts in (s.open - dt.timedelta(minutes=1), s.close):
        b = Bar(ts=ts, open=9.0, high=9.0, low=9.0, close=9.0, volume=1.0)
        book.record_versions(symbol="TSLA", source="webull", endpoint="api.webull.com",
                             delay_minutes=0.0, bars=[b], first_seen=fa, at=fa)
        book.record_final(symbol="TSLA", source="webull", endpoint="api.webull.com",
                          delay_minutes=0.0, bar=b, final_at=fa, confirmed_by=fa)
    got = _loader(data_dir).prior_sessions(NOW)
    sess = next(x for x in got.usable if x.day == day)
    assert len(sess.bars) == 390
    assert all(s.open <= b.ts < s.close for b in sess.bars)


def test_the_first_20_minutes_set_used_the_usable_rule(data_dir):
    """D5a reads the 20 most recent sessions whose 09:30-09:49 minutes are all present,
    whatever the rest of the day holds. It is not the usable set."""
    dec4 = _sessions_before(TODAY, 1)[0]
    _rewrite(data_dir, dec4, skip=set(range(336, 380)))       # 44 missing at 15:06, like the real file
    one_gap = _sessions_before(TODAY, 3)[2]                    # usable (1 missing) but not first20
    _rewrite(data_dir, one_gap, skip={5})
    got = _loader(data_dir).prior_sessions(NOW)
    usable = [s.day for s in got.usable]
    first20 = [s.day for s in got.first20]
    assert dec4 not in usable and dec4 in first20            # a hole after 09:49
    assert one_gap in usable and one_gap not in first20      # a hole inside 09:30-09:49
    assert len(usable) == 20 and len(first20) == 20
    assert first20 == sorted(d for d in _sessions_before(TODAY, 22)
                             if d != one_gap)[-20:]
    why = {x.day: x.reason for x in got.skipped_first20}[one_gap]
    assert "09:30-09:49" in why and "1 of the 20" in why
    assert dec4 in [x.day for x in got.skipped_usable]
    assert dec4 not in [x.day for x in got.skipped_first20]
    # the whole session is given for D5a, not only its first 20 minutes
    held = next(s for s in got.first20 if s.day == dec4)
    assert len(held.bars) == 346 and held.missing_minutes == 44


def test_a_first_20_minutes_session_missing_its_0930_bar_was_given_to_d5a(data_dir):
    day = _sessions_before(TODAY, 2)[1]
    _rewrite(data_dir, day, skip={0})
    got = _loader(data_dir).prior_sessions(NOW)
    assert day not in [s.day for s in got.first20]
    assert day not in [s.day for s in got.usable]


def test_a_half_day_first_20_minutes_set_is_read_on_the_calendar(data_dir):
    half = dt.date(2026, 11, 27)
    got = _loader(data_dir).prior_sessions(NOW)
    assert half in [s.day for s in got.first20]
    _rewrite(data_dir, half, skip={19})                          # the 09:49 minute
    got = _loader(data_dir).prior_sessions(NOW)
    assert half not in [s.day for s in got.first20]


def test_the_prior_sessions_were_read_after_the_open_for_a_fixed_day(data_dir):
    """The wiring passes as_of = min(now, the open). A version that became final after
    ``as_of`` (the refill of a hole at 09:31) is not used that day, whatever ``now`` is."""
    dec4 = _sessions_before(TODAY, 1)[0]
    _rewrite(data_dir, dec4, skip=set(range(336, 380)))
    opened = session_for(TODAY).open
    refill = opened + dt.timedelta(minutes=1)
    s = session_for(dec4)
    book = BarBook(data_dir)
    for k in range(336, 380):                                    # the 1,200-bar request fills it
        ts = s.open + dt.timedelta(minutes=k)
        bar = Bar(ts=ts, open=400.0, high=401.0, low=399.0, close=400.5, volume=10.0)
        book.record_versions(symbol="TSLA", source="webull", endpoint="api.webull.com",
                             delay_minutes=0.0, bars=[bar], first_seen=refill, at=refill)
        book.record_final(symbol="TSLA", source="webull", endpoint="api.webull.com",
                          delay_minutes=0.0, bar=bar, final_at=refill, confirmed_by=refill)
    mid_day = dt.datetime(2026, 12, 7, 11, 0, tzinfo=ET)
    fixed = _loader(data_dir).prior_sessions(mid_day, as_of=opened)
    assert dec4 not in [x.day for x in fixed.usable]
    assert dec4 in [x.day for x in fixed.first20]
    # a loader restarted at 14:00 with the same as_of reads the same sets
    again = _loader(data_dir).prior_sessions(mid_day + dt.timedelta(hours=3), as_of=opened)
    assert [x.day for x in again.usable] == [x.day for x in fixed.usable]
    assert [x.day for x in again.first20] == [x.day for x in fixed.first20]
    assert fixed.as_of == opened
    # the same files read at a clock after the refill do see it
    later = _loader(data_dir).prior_sessions(mid_day)
    assert dec4 in [x.day for x in later.usable]


def test_an_as_of_after_now_was_accepted(data_dir):
    with pytest.raises(ValueError):
        _loader(data_dir).prior_sessions(NOW, as_of=NOW + dt.timedelta(seconds=1))
    with pytest.raises(ValueError):
        _loader(data_dir).prior_sessions(NOW, as_of=dt.datetime(2026, 12, 7, 9, 0))


# -------------------------------------------------------------------- cache
class _Spy:
    def __init__(self, monkeypatch):
        self.calls = 0
        real = BarBook.load_bars

        def counting(book, *a, **kw):
            self.calls += 1
            return real(book, *a, **kw)
        monkeypatch.setattr(BarBook, "load_bars", counting)


OPEN = session_for(TODAY).open


def test_the_prior_sessions_were_read_every_cycle(data_dir, monkeypatch):
    spy = _Spy(monkeypatch)
    loader = _loader(data_dir)
    first = loader.prior_sessions(NOW, as_of=OPEN)
    for i in range(1, 60):                              # 60 cycles, one a minute
        again = loader.prior_sessions(NOW + dt.timedelta(minutes=i), as_of=OPEN)
    assert spy.calls == 1
    assert again is first or again == first


def test_a_short_result_after_the_open_is_not_read_again(tmp_path, monkeypatch):
    """With as_of fixed at the open nothing can change, so a short result is final."""
    spy = _Spy(monkeypatch)
    book = BarBook(tmp_path)
    for day in _sessions_before(TODAY, 19):
        _write_session(book, day)
    loader = _loader(tmp_path)
    got = loader.prior_sessions(NOW, as_of=OPEN)
    assert not got.enough_usable and not got.enough_first20
    assert "19" in got.usable_reason and "20" in got.usable_reason
    for i in range(1, 12):
        loader.prior_sessions(NOW + dt.timedelta(minutes=i), as_of=OPEN)
    assert spy.calls == 1


def test_the_cache_does_not_cross_the_date(data_dir, monkeypatch):
    spy = _Spy(monkeypatch)
    loader = _loader(data_dir)
    loader.prior_sessions(NOW, as_of=OPEN)
    nxt = dt.datetime(2026, 12, 8, 9, 50, tzinfo=ET)
    got = loader.prior_sessions(nxt, as_of=session_for(dt.date(2026, 12, 8)).open)
    assert spy.calls == 2 and got.today == dt.date(2026, 12, 8)


def test_a_pre_open_read_is_kept_for_five_minutes_and_read_again_at_the_open(
        data_dir, monkeypatch):
    spy = _Spy(monkeypatch)
    loader = _loader(data_dir)
    t0 = dt.datetime(2026, 12, 7, 7, 0, tzinfo=ET)
    loader.prior_sessions(t0)
    for i in range(1, 5):                                # 60 s apart: kept
        loader.prior_sessions(t0 + dt.timedelta(seconds=60 * i))
    assert spy.calls == 1
    loader.prior_sessions(t0 + dt.timedelta(minutes=6))  # past 300 s: read again
    assert spy.calls == 2
    loader.prior_sessions(NOW, as_of=OPEN)               # the day's fixed read
    assert spy.calls == 3
    loader.prior_sessions(NOW + dt.timedelta(minutes=5), as_of=OPEN)
    assert spy.calls == 3


def test_a_post_open_read_with_a_moving_as_of_is_read_each_time(data_dir, monkeypatch):
    """The wiring must hand a fixed as_of. If a caller moves it, the answer is point in time
    at each as_of, never a stale cached one."""
    spy = _Spy(monkeypatch)
    loader = _loader(data_dir)
    loader.prior_sessions(NOW)
    loader.prior_sessions(NOW + dt.timedelta(minutes=1))
    assert spy.calls == 2


# ---------------------------------------------------------------- read only
def _tree(root: Path):
    return sorted((str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime_ns)
                  for p in root.rglob("*"))


def test_the_input_loader_wrote_a_file(data_dir):
    before = _tree(data_dir)
    mode = {}
    for p in [data_dir, *data_dir.rglob("*")]:
        mode[p] = stat.S_IMODE(p.stat().st_mode)
        os.chmod(p, 0o555 if p.is_dir() else 0o444)       # a write would now raise
    try:
        loader = _loader(data_dir)
        loader.prior_sessions(NOW)
        loader.prior_sessions(NOW + dt.timedelta(minutes=10), as_of=OPEN)
    finally:
        for p, m in mode.items():
            os.chmod(p, m)
    assert _tree(data_dir) == before


def test_the_input_loader_has_no_write_call_in_its_source():
    tree = ast.parse(MODULE.read_text())
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name in {"write", "write_text", "write_bytes", "mkdir", "touch", "unlink",
                        "rename", "replace", "remove", "rmtree", "copy", "copyfile",
                        "makedirs", "record_versions", "record_final", "record_aggregates",
                        "record_closed_bars", "record_serve", "_append"}:
                bad.append((name, node.lineno))
            if name == "open":
                modes = [a for a in node.args[1:2]] + [k.value for k in node.keywords
                                                       if k.arg == "mode"]
                bad.append(("open", node.lineno)) if modes else None
    assert not bad, bad


def test_the_input_loader_imports_no_network_and_no_order_path():
    tree = ast.parse(MODULE.read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.add(("." * node.level) + (node.module or ""))
    allowed_tbot = {"tbot.data.bars", "tbot.market_calendar", "tbot.storage.bar_book"}
    for m in mods:
        top = m.split(".")[0]
        if top == "tbot":
            assert m in allowed_tbot, m
        else:
            assert top in {"__future__", "dataclasses", "datetime", "hashlib", "logging",
                           "math", "typing", "os", "collections", "pathlib"}, m
    text = MODULE.read_text()
    for banned in ("httpx", "requests", "urllib", "socket", "subprocess", "broker",
                   "OrderIntent", "submit(", "environ", "getenv"):
        assert banned not in text, banned


# ----------------------------------------------------------------- D2 label
def _closes_for(today: dt.date, rets: list[float], *, start: float = 200.0):
    """Calendar-true (date, close) rows: ``len(rets) + 1`` sessions ending the session
    before ``today``; the log return into session k is ``rets[k - 1]``."""
    days = sorted(_sessions_before(today, len(rets) + 1))
    px = start
    rows = [(days[0], px)]
    for d, r in zip(days[1:], rets, strict=True):
        px = px * math.exp(r)
        rows.append((d, px))
    return rows


def _rd_label(rows):
    """R-D's definition (PREREG section 1, D2; rd_lib.labels), independent of src, in numpy."""
    c = np.array([x[1] for x in rows])
    lr = np.log(c[1:] / c[:-1])                                        # 270 returns
    rv = np.array([lr[i:i + 20].std(ddof=1) for i in range(len(lr) - 19)])   # 251 values
    hist, today = rv[:250], rv[250]
    q33, q67 = np.quantile(hist, [1 / 3, 2 / 3])
    label = "low" if today < q33 else ("high" if today > q67 else "middle")
    return label, float(today), float(q33), float(q67)


def _random_rets(seed: int, n: int = 270, scale: float = 0.02):
    rnd = random.Random(seed)
    return [rnd.gauss(0.0, scale * (0.5 + rnd.random())) for _ in range(n)]


def test_the_label_disagreed_with_r_d_s_definition():
    for seed in range(12):
        rets = _random_rets(seed)
        rows = _closes_for(TODAY, rets)
        want = _rd_label(rows)
        got = mi.d2_label(rows, TODAY)
        assert got.label == want[0], seed
        assert got.rv20 == pytest.approx(want[1], rel=1e-9)
        assert got.q33 == pytest.approx(want[2], rel=1e-9)
        assert got.q67 == pytest.approx(want[3], rel=1e-9)
        assert got.reason is None
        assert got.n_closes == 271
        assert got.first_date == rows[0][0] and got.last_date == rows[-1][0]


def _two_level(today_amp: float):
    """A hand-computed case. Windows of 20 returns that alternate +a, -a have rv = a *
    sqrt(20/19) exactly. The first 125 returns have a = 0.01 and the next 125 a = 0.03; the
    last 20 have a = ``today_amp``. The 1/3 quantile of the 250 window values (index 83.0)
    is a pure 0.01 window and the 2/3 quantile (index 166.0) a pure 0.03 window."""
    rets = []
    for i in range(250):
        a = 0.01 if i < 125 else 0.03
        rets.append(a if i % 2 == 0 else -a)
    for i in range(20):
        rets.append(today_amp if i % 2 == 0 else -today_amp)
    return rets


@pytest.mark.parametrize(("amp", "label"), [(0.005, "low"), (0.02, "middle"),
                                            (0.05, "high")])
def test_the_label_by_hand(amp, label):
    rows = _closes_for(TODAY, _two_level(amp))
    got = mi.d2_label(rows, TODAY)
    c = math.sqrt(20 / 19)
    assert got.label == label
    assert got.rv20 == pytest.approx(amp * c, rel=1e-9)
    assert got.q33 == pytest.approx(0.01 * c, rel=1e-9)
    assert got.q67 == pytest.approx(0.03 * c, rel=1e-9)


def test_a_value_exactly_on_a_cut_is_middle():
    """R-D: low if rv20 < q33, high if rv20 > q67. On the cut it is middle."""
    assert mi._label_of(0.01, 0.01, 0.03) == "middle"
    assert mi._label_of(0.03, 0.01, 0.03) == "middle"
    assert mi._label_of(0.0099999, 0.01, 0.03) == "low"
    assert mi._label_of(0.0300001, 0.01, 0.03) == "high"
    assert mi._label_of(0.02, 0.01, 0.03) == "middle"


def test_the_quantile_is_numpys_linear_one():
    for n, q in ((250, 1 / 3), (250, 2 / 3), (7, 0.5), (11, 0.25)):
        rnd = random.Random(n)
        vals = sorted(rnd.random() for _ in range(n))
        assert mi._quantile(vals, q) == pytest.approx(float(np.quantile(vals, q)),
                                                      rel=1e-12, abs=1e-15)


def test_the_daily_closes_kept_todays_row():
    """The vendor's history can carry a row for today (a forming bar). Today's row is
    dropped, whatever its value: it must not move the label and must not be the last
    date used."""
    rows = _closes_for(TODAY, _random_rets(3))
    clean = mi.d2_label(rows, TODAY)
    for extra in ((TODAY, 9999.0), (TODAY + dt.timedelta(days=1), 0.01)):
        got = mi.d2_label([*rows, extra], TODAY)
        assert got == clean
    assert clean.last_date == _sessions_before(TODAY, 1)[0]
    assert mi.d2_label([*rows, (TODAY, 9999.0)], TODAY).label != "unknown"


def test_the_volatility_window_was_one_session_behind():
    """The newest row must be the exchange calendar's PREVIOUS session. A series that stops
    one session early is unknown, never a window shifted back by one session."""
    full = _closes_for(TODAY, _random_rets(5, n=271))           # 272 rows
    behind = full[:-1]                                           # ends two sessions back
    got = mi.d2_label(behind, TODAY)
    assert got.label == "unknown" and got.rv20 is None
    assert "previous session" in got.reason
    assert str(_sessions_before(TODAY, 1)[0]) in got.reason


def test_a_missing_session_in_the_closes_gave_a_label():
    rows = _closes_for(TODAY, _random_rets(6))
    gone = rows[100][0]
    got = mi.d2_label(rows[:100] + rows[101:], TODAY)
    assert got.label == "unknown"
    assert str(gone) in got.reason and "missing" in got.reason


def test_an_unadjusted_split_reached_the_volatility_label():
    rets = _random_rets(7)
    rets[130] = math.log(1 / 3.0)                  # a 3-for-1 split read as a price drop
    got = mi.d2_label(_closes_for(TODAY, rets), TODAY)
    assert got.label == "unknown" and got.rv20 is None
    assert "split" in got.reason


def test_a_return_just_under_the_split_limit_is_a_return():
    rets = _random_rets(8)
    rets[130] = -0.299
    got = mi.d2_label(_closes_for(TODAY, rets), TODAY)
    assert got.label != "unknown"
    rets[130] = 0.31
    assert mi.d2_label(_closes_for(TODAY, rets), TODAY).label == "unknown"


def test_a_failed_closes_read_was_read_as_not_calm():
    """An empty list is a failed read. It is unknown, with a reason, and never a label."""
    for rows in ([], None, ()):
        got = mi.d2_label(rows, TODAY)
        assert got.label == "unknown"
        assert got.rv20 is None and got.q33 is None and got.q67 is None
        assert got.reason and "no daily closes" in got.reason
    assert mi.UNKNOWN == "unknown" and mi.UNKNOWN not in (mi.LOW, mi.MIDDLE, mi.HIGH)


def test_the_label_was_computed_from_fewer_than_250_prior_values():
    full = _closes_for(TODAY, _random_rets(9, n=270))
    assert mi.d2_label(full, TODAY).label != "unknown"
    short = full[1:]                                   # 270 closes: 249 prior rv20 values
    got = mi.d2_label(short, TODAY)
    assert got.label == "unknown" and got.rv20 is None
    assert "271" in got.reason
    assert mi.d2_label(full[5:], TODAY).label == "unknown"
    more = _closes_for(TODAY, _random_rets(9, n=300))        # 301 closes: the newest 271 count
    got = mi.d2_label(more, TODAY)
    assert got.n_closes == 271
    assert got.first_date == sorted(_sessions_before(TODAY, 271))[0]


def test_the_session_was_read_on_the_utc_date_for_d2():
    """At 20:30 ET on Fri 4 Dec the market date is Dec 4 (the UTC date is Dec 5). Today's
    row (Dec 4) is dropped and the window ends on Thu 3 Dec."""
    evening = dt.datetime(2026, 12, 4, 20, 30, tzinfo=ET)
    dec4 = dt.date(2026, 12, 4)
    rows = _closes_for(dec4, _random_rets(10))                 # ends Dec 3
    with_today = [*rows, (dec4, 123.0)]
    got = mi.d2_label(with_today, evening)
    assert got.label != "unknown" and got.last_date == dt.date(2026, 12, 3)
    assert got == mi.d2_label(rows, dec4)
    assert mi.d2_label(with_today, evening.astimezone(dt.UTC)) == got


def test_d2_naive_clock_is_an_error():
    with pytest.raises(ValueError):
        mi.d2_label([], dt.datetime(2026, 12, 7, 9, 50))


@pytest.mark.parametrize("bad", [0.0, -5.0, float("nan"), float("inf"), True, "n/a", None])
def test_a_bad_close_is_unknown_not_a_number(bad):
    rows = _closes_for(TODAY, _random_rets(11))
    rows[50] = (rows[50][0], bad)
    got = mi.d2_label(rows, TODAY)
    assert got.label == "unknown" and got.rv20 is None and got.reason


def test_the_label_never_raises_on_odd_rows():
    for rows in ([(1, 2)], [("x", 1.0)], [(dt.date(2026, 12, 4),)], 5, "abc",
                 [(dt.date(2026, 12, 4), 1.0), (dt.date(2026, 12, 4), 2.0)]):
        got = mi.d2_label(rows, TODAY)           # type: ignore[arg-type]
        assert got.label == "unknown"


def test_a_vendor_that_repeats_a_date_keeps_the_later_row():
    rows = _closes_for(TODAY, _random_rets(12))
    first = rows[40]
    dup = [(first[0], first[1] * 5.0), *rows]               # an earlier copy, then the row
    assert mi.d2_label(dup, TODAY) == mi.d2_label(rows, TODAY)


def test_the_closes_hash_is_over_the_rows_used_and_changes_with_them():
    rows = _closes_for(TODAY, _random_rets(13, n=270))
    a = mi.d2_label(rows, TODAY)
    text = "\n".join(f"{d.isoformat()}:{c!r}" for d, c in rows)
    assert a.closes_sha256 == hashlib.sha256(text.encode()).hexdigest()
    rows2 = list(rows)
    rows2[-1] = (rows2[-1][0], rows2[-1][1] * 1.001)
    assert mi.d2_label(rows2, TODAY).closes_sha256 != a.closes_sha256


def test_a_calendar_that_raises_makes_the_label_unknown(monkeypatch):
    def boom(day):
        raise RuntimeError("calendar down")
    monkeypatch.setattr(mi, "session_for", boom)
    got = mi.d2_label(_closes_for(TODAY, _random_rets(14)), TODAY)
    assert got.label == "unknown" and "calendar" in got.reason


def test_a_saturday_still_gives_the_previous_friday():
    sat = dt.date(2026, 12, 5)
    rows = _closes_for(dt.date(2026, 12, 7), _random_rets(15))        # ends Fri Dec 4
    got = mi.d2_label(rows, sat)
    assert got.label != "unknown" and got.reason is None
    assert got.last_date == dt.date(2026, 12, 4)
