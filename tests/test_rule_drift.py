"""The tier drift check (LEARNING-LOOP T3.8, 17 Nov 2026).

Every test is named after the mistake it guards. The bought-data cache is a temporary folder of
tiny OPRA ``cbbo-1m`` files (the real header, a first and a last row); the own book is a
temporary parquet book. Nothing here touches ``~/.trading-bot`` and nothing is bought.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import session_for
from tbot.research import opra_cache
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.research import drift, loop_db
from tests._rule_replay_support import book_quote, write_option_book

DAYS = [dt.date(2026, 9, 28), dt.date(2026, 9, 29), dt.date(2026, 9, 30), dt.date(2026, 10, 1)]


def _ns(when: dt.datetime) -> int:
    return int(when.astimezone(dt.UTC).timestamp()) * 1_000_000_000


def write_slice(cache, day: dt.date, *, first: str = "13:31", last: str = "19:59",
                name: str | None = None) -> None:
    """A tiny ``cbbo-1m`` file for ``day``: the real header and a first and a last row (the
    discovery reads only those). Times are UTC, as the vendor writes them."""
    cache.mkdir(parents=True, exist_ok=True)
    rows = [opra_cache.CBBO_HEADER]
    for stamp in (first, last):
        hour, minute = (int(x) for x in stamp.split(":"))
        ts = _ns(dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=dt.UTC))
        rows.append(f"{ts},{ts},1,1,100,A,1000000000,1,0,1000000000,1100000000,1,1,1,1")
    (cache / (name or f"timeseries.get_range.{day:%Y%m%d}.bin")).write_text("\n".join(rows) + "\n")


def result(net: float, lots: int = 2, judged: bool = True) -> drift.TierResult:
    return drift.TierResult(net, lots, judged)


def everything(net: float, controls=drift.CONTROL_IDS, judged: bool = True) -> dict:
    return {c: result(net, judged=judged) for c in controls}


# -------------------------------------------------------------------- what is held in both
def test_no_bought_data_overlapping_the_book_read_as_anything_but_insufficient_0_sessions(
        tmp_path):
    out = drift.check(own_dates=DAYS, bought={}, bought_note=None,
                      own=lambda day: everything(1.0))
    assert out["status"] == "insufficient" and out["sessions"] == 0
    assert out["reads"].startswith("insufficient (0 sessions)")
    assert "no bought OPRA session overlaps the own book" in out["reads"]
    assert out["held_in_both"] == []


def test_a_cache_that_was_not_named_or_is_not_there_read_as_an_empty_overlap(tmp_path):
    for cache in (None, tmp_path / "nowhere"):
        bought, note = drift.bought_sessions(cache)
        assert bought == {} and note
        out = drift.check(own_dates=DAYS, bought=bought, bought_note=note,
                          own=lambda day: everything(1.0))
        assert out["reads"].startswith("insufficient (0 sessions)") and note in out["reads"]


def test_a_twelve_minute_slice_counted_as_a_session_held(tmp_path):
    cache = tmp_path / "cache"
    write_slice(cache, DAYS[0])                                      # the full session
    write_slice(cache, DAYS[1], first="13:31", last="13:41")          # 12 minutes of a day
    bought, note = drift.bought_sessions(cache)
    assert note is None and set(bought) == {DAYS[0]}
    assert bought[DAYS[0]] == pytest.approx(388.0)


def test_a_half_day_session_was_judged_against_390_minutes(tmp_path):
    """The day after Thanksgiving closes at 13:00: a slice of 208 minutes is the whole session."""
    day = dt.date(2026, 11, 27)
    assert (session_for(day).close - session_for(day).open).total_seconds() / 60.0 == 210.0
    cache = tmp_path / "cache"
    write_slice(cache, day, first="14:31", last="17:58")              # 14:31Z = 09:31 EST
    bought, _ = drift.bought_sessions(cache)
    assert list(bought) == [day]


def test_the_own_book_and_the_cache_agree_on_what_is_held_in_both(tmp_path):
    cache, book = tmp_path / "cache", tmp_path / "book"
    for day in DAYS[:3]:
        write_slice(cache, day)
    for day in DAYS[1:]:
        when = session_for(day).open + dt.timedelta(minutes=30)
        write_option_book(book, [book_quote(at=when, expiry=dt.date(2026, 12, 18))],
                          name=f"book-{day:%d}-aaaa")
    own = drift.own_book_dates(book)
    bought, _ = drift.bought_sessions(cache)
    assert own == DAYS[1:] and set(bought) == set(DAYS[:3])
    assert drift.held_in_both(own, bought) == [DAYS[1], DAYS[2]]


# ------------------------------------------------------------ the bought side is not built
def test_a_session_held_in_both_was_compared_though_the_bought_replay_is_not_built():
    bought = {d: 388.0 for d in DAYS}
    out = drift.check(own_dates=DAYS, bought=bought, bought_note=None,
                      own=lambda day: everything(5.0))
    assert out["status"] == "insufficient" and out["sessions"] == 0
    assert out["reads"].startswith("insufficient (0 sessions compared, floor 30)")
    assert "4 session(s) are held in both tiers" in out["reads"]
    assert "T1.4 bought.py" in out["reads"]
    assert set(out["not_compared"]) == {d.isoformat() for d in DAYS}
    assert all("is not built" in why for why in out["not_compared"].values())
    assert "difference" not in out


def test_a_session_neither_tier_could_give_named_only_the_first_reason():
    out = drift.check(own_dates=DAYS, bought={d: 388.0 for d in DAYS}, bought_note=None,
                      own=lambda day: drift.Unavailable("the nightly has not replayed it"))
    why = out["not_compared"][DAYS[0].isoformat()]
    assert "own tier: the nightly has not replayed it" in why
    assert "bought tier:" in why and "is not built" in why


def test_a_session_the_nightly_never_replayed_was_read_as_a_zero_net(tmp_path):
    conn = loop_db.open_db(tmp_path)
    with loop_db.transaction(conn):
        loop_db.insert_rows(conn, "session_result", [{
            "rule_id": c, "version": 1, "tier": "webull_chain", "session_date": "2026-09-29",
            "judged": 1, "exposure": 1, "lots": 3, "net": 12.5, "kind": "control"}
            for c in drift.CONTROL_IDS] + [{
                "rule_id": "long_term@one_a_day", "version": 1, "tier": "webull_chain",
                "session_date": "2026-09-30", "judged": 1, "exposure": 1, "lots": 1, "net": 99.0,
                "kind": "rule"}])
    own = drift.own_replay_from_db(conn, "webull_chain")
    ok = own(dt.date(2026, 9, 29))
    assert set(ok) == set(drift.CONTROL_IDS) and ok["long_term@base"].net == 12.5
    missing = own(dt.date(2026, 9, 30))              # only a RULE has a row that day
    assert isinstance(missing, drift.Unavailable)
    assert isinstance(own(dt.date(2026, 10, 1)), drift.Unavailable)
    conn.close()


# ------------------------------------------------------------------------------- the floor
def _stand_in(shift: float):
    return lambda day: everything(10.0 + shift + (day.toordinal() % 3))


def _held(n: int) -> list[dt.date]:
    out, day = [], dt.date(2026, 1, 5)
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def test_29_sessions_were_enough_and_30_were_one_too_many():
    days = _held(29)
    bought = {d: 388.0 for d in days}
    out = drift.check(own_dates=days, bought=bought, bought_note=None,
                      own=_stand_in(0.0), bought_replay=_stand_in(-2.0))
    assert out["sessions"] == 29 and out["status"] == "insufficient"
    assert out["reads"].startswith("insufficient (29 sessions compared, floor 30)")
    assert "difference" not in out
    days = _held(30)
    bought = {d: 388.0 for d in days}
    out = drift.check(own_dates=days, bought=bought, bought_note=None,
                      own=_stand_in(0.0), bought_replay=_stand_in(-2.0))
    assert out["sessions"] == 30 and out["status"] == "measured"
    assert drift.FLOOR_SESSIONS == stats.MIN_INDEPENDENT == 30


def test_the_difference_was_pooled_or_summed_the_wrong_way_round():
    days = _held(40)
    bought = {d: 388.0 for d in days}
    out = drift.check(own_dates=days, bought=bought, bought_note=None,
                      own=_stand_in(0.0), bought_replay=_stand_in(-2.0))
    for control in drift.CONTROL_IDS:
        row = out["difference"][control]
        assert row["own_mean"] - row["bought_mean"] == pytest.approx(2.0)
        gap = row["own_minus_bought"]
        assert gap["n"] == 40 and gap["mean"] == pytest.approx(2.0)
        assert gap["sd"] == pytest.approx(0.0, abs=1e-9)
        assert gap["low"] == pytest.approx(2.0) and gap["high"] == pytest.approx(2.0)
    assert "a difference between two tiers, not a pooled result" in out["reads"]
    assert out["label"].startswith("tier drift: a difference between two replays")


def test_the_interval_used_the_normal_quantile_not_the_students_t():
    diffs = [1.0, 3.0, -2.0, 4.0, 0.5, 2.5, 3.5, -1.0, 2.0, 1.5]
    got = drift._interval(diffs)
    mean = sum(diffs) / len(diffs)
    sd = (sum((d - mean) ** 2 for d in diffs) / 9) ** 0.5
    t = stats.student_t_quantile(0.975, 9)
    assert t == pytest.approx(2.262, abs=1e-3), "a t of 9 degrees of freedom, not 1.96"
    assert got["low"] == pytest.approx(mean - t * sd / 10 ** 0.5)
    assert got["high"] == pytest.approx(mean + t * sd / 10 ** 0.5)


def test_a_degraded_session_on_either_tier_was_compared():
    days = _held(33)
    bought = {d: 388.0 for d in days}

    def own(day):
        return everything(5.0, judged=day != days[3])

    def theirs(day):
        return everything(4.0, judged=day != days[7])

    out = drift.check(own_dates=days, bought=bought, bought_note=None, own=own,
                      bought_replay=theirs)
    assert out["sessions"] == 31
    assert {days[3].isoformat(), days[7].isoformat()} == set(out["not_compared"])
    assert all("degraded" in why for why in out["not_compared"].values())


def test_a_control_missing_on_one_tier_left_the_session_in_the_comparison():
    days = _held(31)
    bought = {d: 388.0 for d in days}
    gone = drift.CONTROL_IDS[0]
    out = drift.check(own_dates=days, bought=bought, bought_note=None, own=_stand_in(0.0),
                      bought_replay=lambda day: everything(
                          1.0, controls=[c for c in drift.CONTROL_IDS if c != gone]
                          if day == days[0] else drift.CONTROL_IDS))
    assert out["sessions"] == 30 and gone in out["not_compared"][days[0].isoformat()]


def test_a_missing_net_was_read_as_zero():
    days = _held(31)
    bought = {d: 388.0 for d in days}

    def own(day):
        data = everything(5.0)
        if day == days[0]:
            data[drift.CONTROL_IDS[0]] = result(None)       # judged, but no net
        return data

    out = drift.check(own_dates=days, bought=bought, bought_note=None, own=own,
                      bought_replay=_stand_in(0.0))
    assert out["sessions"] == 30 and days[0].isoformat() in out["not_compared"]


# ---------------------------------------------------------------- reads only, buys nothing
def test_the_drift_check_imported_the_vendor_that_can_spend():
    import ast
    import pathlib
    src = pathlib.Path(drift.__file__).read_text()
    names = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
            names += [f"{node.module}.{a.name}" for a in node.names]
        elif isinstance(node, ast.Import):
            names += [a.name for a in node.names]
    assert not any(n.startswith("tbot.data.databento") for n in names), names
    assert not any(n.split(".")[0] in {"socket", "requests", "httpx", "urllib", "http"}
                   for n in names), names
