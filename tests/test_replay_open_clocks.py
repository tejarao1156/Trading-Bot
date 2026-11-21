"""The nightly open-clock replay (``scripts/replay_open_clocks.py``).

Every test here is named after a mistake, and each was proved by reinstating
that mistake and watching the named test fail. A test that passes both ways is
decoration and worse than none.

The script is an analysis tool off the trading path. Nothing here uses the
network, a broker, a model or the live ledger: the real entries come from a
fixture of the bot's own recorded chains, and every other book is a synthetic
parquet written under ``tmp_path``.
"""

from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import gzip
import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tbot.market_calendar import ET
from tbot.research.metrics import MIN_SAMPLE
from tbot.research.option_book_replay import BookQuote
from tbot.shadow_learning.compute.opening_drive import drive_budget
from tbot.storage.option_book import DIR_NAME, SCHEMA
from tests.legacy_caps import LEGACY_CAPS
from tests.legacy_drive_trigger import legacy_drive_trigger  # noqa: F401
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON
from tests.legacy_friday import LEGACY_FRIDAY

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "replay_open_clocks.py"
_FIXTURE = Path(__file__).parent / "fixtures" / "open_clock_real_entries.json.gz"
UTC = dt.UTC


def _load_script():
    """The script as a module, registered first so ``@dataclass`` can resolve it."""
    spec = importlib.util.spec_from_file_location("replay_open_clocks", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["replay_open_clocks"] = mod
    spec.loader.exec_module(mod)
    return mod


rc = _load_script()

DAY = dt.date(2026, 9, 29)          # a Tuesday; 09:30 ET is 13:30 UTC (EDT)
PUT = "TSLA261002P00335000"
CALL = "TSLA261002C00375000"
EXPIRY = dt.date(2026, 10, 2)
OPEN_PX = 100.0


def at(hh: int, mm: int, ss: int = 0, *, day: dt.date = DAY) -> dt.datetime:
    """An Eastern wall-clock time as the aware UTC instant a row is stamped with."""
    return dt.datetime.combine(day, dt.time(hh, mm, ss), tzinfo=ET).astimezone(UTC)


# ----------------------------------------------------------- a synthetic book
def _row(*, ingest: dt.datetime, und: float, occ: str, bid: float | None,
         ask: float | None, source: str = "webull_chain", lag_s: float = 5.0,
         day: dt.date = DAY, oi: float | None = 500.0, theta: float | None = -0.20,
         expiry: dt.date = EXPIRY) -> dict:
    """One recorded row of a contract that passes every filter of the drive."""
    taken = ingest - dt.timedelta(seconds=lag_s)
    mid = None if bid is None or ask is None else (bid + ask) / 2.0
    right = occ[-9:-8]
    return {
        "snapshot_key": f"{source}@{ingest.isoformat()}",
        "occ_symbol": occ, "root": "TSLA", "right": right,
        "strike": float(occ[-8:]) / 1000.0, "expiry": expiry,
        "dte": (expiry - day).days,
        "bid": bid, "ask": ask, "bid_size": 10.0, "ask_size": 10.0, "mid": mid,
        "last": None, "last_trade_at": None, "volume": 100.0, "volume_known": True,
        "open_interest": oi, "open_interest_known": oi is not None,
        "iv": 0.45, "iv_known": True,
        "delta": 0.30 if right == "C" else -0.30, "gamma": 0.01, "theta": theta,
        "vega": 0.10, "vega_known": True,
        "snapshot_ts": taken, "ingest_ts": ingest, "market_date": day,
        "source": source, "spot": und, "underlying_last": und,
        "underlying_realtime": True, "data_age_s": lag_s, "age_is_measured": True,
        "assumed_delay_s": None, "publisher_stamped": True,
        "greeks_source": "vendor", "greeks_solved_at": None, "solved_rate": None,
        "solved_rate_source": None, "quoted_at": None, "quote_age_s": None,
        "field_sources": None, "recorded_at": ingest,
        "fetched_at": None, "carried": None,
        "session_phase": None, "book_scope": None,
        "delta_known": None, "gamma_known": None, "theta_known": None,
    }


@dataclasses.dataclass
class S:
    """One snapshot: when it was held, the print it carries and the put/call quote."""

    ingest: dt.datetime
    und: float
    bid: float | None = 1.00
    ask: float | None = 1.02
    source: str = "webull_chain"
    lag_s: float = 5.0
    occs: tuple[str, ...] = (PUT, CALL)
    """Which contracts this snapshot quotes: a contract can be absent from one."""
    oi: float | None = 500.0
    theta: float | None = -0.20
    expiry: dt.date = EXPIRY


def _write_book(root: Path, snaps: list[S], *, day: dt.date = DAY) -> Path:
    rows = []
    for s in snaps:
        for occ in s.occs:
            rows.append(_row(ingest=s.ingest, und=s.und, occ=occ, bid=s.bid, ask=s.ask,
                             source=s.source, lag_s=s.lag_s, day=day, oi=s.oi,
                             theta=s.theta, expiry=s.expiry))
    directory = root / DIR_NAME / f"date={day.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(
        [{f.name: r[f.name] for f in SCHEMA} for r in rows], schema=SCHEMA),
        directory / "book-0001-test.parquet")
    return root


def _minutes(first: tuple[int, int], last: tuple[int, int], und, *, day: dt.date = DAY,
             **kw) -> list[S]:
    """One snapshot a minute from ``first`` to ``last`` inclusive, at :05 seconds."""
    out = []
    t = at(first[0], first[1], 5, day=day)
    end = at(last[0], last[1], 5, day=day)
    while t <= end:
        out.append(S(t, und(t) if callable(und) else und, **kw))
        t += dt.timedelta(minutes=1)
    return out


ACCOUNT = [rc.AccountPoint(at(9, 29), 900.0, 800.0)]


REAL_ENTRIES_FRACTION = LEGACY_CAPS["max_position_fraction"]
"""R2's per-position share of buying power when the twelve real entries were placed (0.25).

The replay's ``rule_config`` is "the rule as shipped" and so follows ``config.DEFAULTS``, which
moved to 0.40 on 13 Oct 2026 (the operator's "you can increase the buying cap", paper only).
These tests are about what the drive DID: the real picks reproduce only under the fraction they
were made under, and the synthetic books below are sized in the cap's own arithmetic (25% of
$800 is $200). The fraction is therefore an INPUT here, declared once, never inherited."""


def _then(cfg: dict) -> dict:
    """``cfg`` with R2's fraction -- and the entry decay horizon -- at the values the recorded
    entries were decided under.

    The horizon is the two hours the drive's 65% a day ceiling was derived on
    (``tests/legacy_entry_horizon.py``): the shipped one became the ladder's one hour on
    13 Oct 2026 (130%), and the twelve real contracts reproduce only under the ceiling they
    were bought under, exactly as they reproduce only under the 25% share.

    And the $250 cap, the fifteen-trade day and the 45-day window (``tests/legacy_friday.py``):
    FRIDAY-MODE (19 Oct 2026) moved the paper settings, and the window-edge tests below are about
    the edge of the window the entries were decided in."""
    return {**cfg, **LEGACY_FRIDAY, "max_position_fraction": REAL_ENTRIES_FRACTION,
            **LEGACY_ENTRY_HORIZON}


def _replay(root: Path, *, opens=None, logged=None, accounts=ACCOUNT):
    return rc.replay_sessions(root, accounts=accounts,
                              opens_file=opens or {DAY: OPEN_PX},
                              logged_opens=logged or {},
                              cfg=_then(rc.rule_config()))


def _result(rp, clock: str, day: dt.date = DAY):
    (one,) = [r for r in rp.results if r.clock == clock and r.day == day]
    return one


# ------------------------------------------------------------ the real entries
def _entries() -> list[dict]:
    with gzip.open(_FIXTURE, "rt") as fh:
        return json.load(fh)["entries"]


def _chain(entry: dict) -> list:
    """The recorded chain of a real decision, through the script's own conversion."""
    out = []
    for r in entry["rows"]:
        bq = BookQuote(
            occ_symbol=r["occ_symbol"], snapshot_key="fixture",
            taken_at=dt.datetime.fromisoformat(entry["snapshot_ingest_ts"]),
            source="webull_chain", expiry=dt.date.fromisoformat(r["expiry"]),
            right=r["right"], strike=r["strike"], bid=r["bid"], ask=r["ask"],
            bid_size=r["bid_size"], ask_size=r["ask_size"], recorded_mid=None,
            theta=r["theta"], delta=r["delta"])
        out.append(rc.to_option_quote(bq, r))
    return out


def _pick(entry: dict, *, budget: float | None = None) -> str | None:
    cfg = _then(rc.rule_config(entry["budget_share"]))
    when = dt.datetime.fromisoformat(entry["snapshot_ingest_ts"])
    if budget is None:
        budget = rc.entry_budget(rc.AccountPoint(
            dt.datetime.fromisoformat(entry["decision_at"]), entry["equity"],
            entry["buying_power"]), cfg)
    sign = 1 if entry["direction"] == "up" else -1
    got = rc.pick_contract(
        _chain(entry), direction=entry["direction"], move=sign * 0.01,
        official_open=1.0, last=1.0 + sign * 0.01,
        asof=dt.date.fromisoformat(entry["market_date"]), budget=budget, cfg=cfg,
        at=when, ingest_ts=when)
    return got.occ_symbol if got else None


def test_the_open_clock_replay_picks_the_contract_the_drive_really_bought():
    """Eleven of the bot's twelve real entries are Monday's and Tuesday's.

    A prototype of this replay re-implemented the contract rule; two copies of a
    rule is the defect ``option_book_replay`` documents. This one calls
    ``select_contract`` and is held to the contracts the account actually
    bought, on the chains it actually saw.
    """
    entries = [e for e in _entries() if e["market_date"] <= "2026-09-29"]
    assert len(entries) == 11, "the fixture lost a real entry"
    wrong = [(e["decision_at"], e["bought"], _pick(e)) for e in entries
             if _pick(e) != e["bought"]]
    assert not wrong, f"the replay no longer picks what the bot bought: {wrong}"


def test_the_twelfth_real_entry_remains_a_documented_difference():
    """1 Oct 11:10: the bot bought the 7 Oct call, the rule picks the 5 Oct one.

    Only the volatility surface's RICH skip or the repriced limit can explain
    it and neither is replayed (design section 2.2, R1). Pinned so that a day
    this stops being true is noticed and the document is corrected, not so that
    it is believed to be right.
    """
    (twelfth,) = [e for e in _entries() if e["market_date"] == "2026-10-01"]
    assert twelfth["bought"] == "TSLA261007C00377500"
    assert _pick(twelfth) == "TSLA261005C00370000"


def test_the_open_clock_replay_budget_followed_equity_not_buying_power():
    """R2's cap is 25% of buying power; a cap read off equity buys other contracts.

    Equity ran $100-180 above buying power on the recorded mornings. Measured on
    the twelve real picks: 11 reproduce on buying power and 5 on equity.
    """
    entries = _entries()
    by_bp = sum(_pick(e) == e["bought"] for e in entries)
    assert by_bp == 11, by_bp

    cfg = _then(rc.rule_config(1.0))
    acct = rc.AccountPoint(at(9, 30), equity=900.0, buying_power=800.0)
    assert rc.entry_budget(acct, cfg) == pytest.approx(
        drive_budget(cfg, live_cap=cfg["max_position_fraction"] * 800.0))
    assert rc.entry_budget(acct, cfg) != pytest.approx(
        drive_budget(cfg, live_cap=cfg["max_position_fraction"] * 900.0))

    # the control: the same twelve with the cap taken from equity, as a prototype
    # could have, so the fixture is shown to be able to tell the two apart
    def on_equity(e: dict) -> str | None:
        cfg_e = _then(rc.rule_config(e["budget_share"]))
        return _pick(e, budget=drive_budget(
            cfg_e, live_cap=cfg_e["max_position_fraction"] * e["equity"]))

    assert sum(on_equity(e) == e["bought"] for e in entries) == 5


# ------------------------------------------------------------- recording gaps
def test_an_exit_across_a_recording_gap_was_valued_at_zero(tmp_path):
    """29 Sep had a 17-minute hole. An exit that fell inside it has no price.

    Valued at zero it is a total loss; valued at the first bid after the hole it
    is a price nobody quoted at that moment. It is unresolved, and it is left
    out of every total rather than counted as a number.
    """
    snaps = _minutes((9, 30), (9, 50), 99.0, bid=1.00, ask=1.02)
    snaps += _minutes((10, 7), (11, 50), 99.0, bid=2.00, ask=2.02)   # the hole
    _write_book(tmp_path, snaps)
    rp = _replay(tmp_path)

    res = _result(rp, "09:40")
    assert res.status == rc.STATUS_TRADED and res.trade is not None
    trade = res.trade
    assert trade.symbol == PUT and trade.ask == pytest.approx(1.02)

    gap = trade.base[15]            # nominal 09:55:05, next snapshot 10:07:05
    assert gap.pnl is None, f"a gap exit was given a price: {gap}"
    assert "recording gap" in gap.why
    assert trade.pess[15].pnl is None

    resolved = trade.base[45]       # nominal 10:25:05, a normal exit
    assert resolved.exit_bid == pytest.approx(2.00)
    assert resolved.pnl == pytest.approx((2.00 - 1.02) * 100 - 0.12)

    # and the report counts it instead of folding it into a total
    assert rc._values([trade], 15, "base") == []
    assert rc._unresolved([trade], 15, "base") == 1
    assert "unresolved 1" in rc.render_report(rp)


def test_the_pessimistic_arm_was_not_pessimistic(tmp_path):
    """One snapshot of delay on each leg: buy at the next ask, sell one bid later."""
    snaps = []
    for s in _minutes((9, 30), (11, 50), 99.0):
        minute = s.ingest.astimezone(ET)
        # asks rise a cent a minute and bids a cent a minute, so a delay costs money
        k = (minute.hour * 60 + minute.minute) - (9 * 60 + 30)
        snaps.append(dataclasses.replace(s, bid=1.00 + 0.01 * k, ask=1.02 + 0.01 * k))
    _write_book(tmp_path, snaps)
    trade = _result(_replay(tmp_path), "09:40").trade
    assert trade is not None
    # base: bought at 09:40's ask 1.12, sold at the 10:25 bid (k=55)
    assert trade.base[45].pnl == pytest.approx((1.55 - 1.12) * 100 - 0.12)
    # pessimistic: bought at 09:41's ask 1.13, sold one snapshot after the 10:26 nominal
    assert trade.pess[45].pnl == pytest.approx((1.57 - 1.13) * 100 - 0.12)
    assert trade.pess[45].pnl != pytest.approx(trade.base[45].pnl)


# -------------------------------------------------------------- point in time
def test_the_open_clock_signal_read_a_print_newer_than_its_own_snapshot(tmp_path):
    """The 09:35 decision may use the 09:35 snapshot's print and nothing later.

    From 09:36 the print is -1.00% from the open; at 09:35 it is -0.10%. A signal
    read off the next snapshot, or the day's last, fires a trade that a bot
    holding only the 09:35 snapshot could not have placed.
    """
    snaps = _minutes((9, 30), (9, 35), 99.9)               # -0.10%: inside 0.30%
    snaps += _minutes((9, 36), (11, 50), 99.0)             # -1.00%
    _write_book(tmp_path, snaps)
    rp = _replay(tmp_path)
    res = _result(rp, "09:35")
    assert res.status == rc.STATUS_INSIDE, res
    assert res.trade is None
    assert _result(rp, "09:40").status == rc.STATUS_TRADED    # the control

    book = rc.load_day_book(tmp_path, DAY)
    i = rc.clock_index(book, "09:35")
    assert rc.read_signal(book.snaps[i], OPEN_PX, 0.003)[0] is None
    assert rc.read_signal(book.snaps[i + 1], OPEN_PX, 0.003)[0] == "down"


def test_the_open_clock_replay_used_a_snapshot_it_did_not_yet_hold(tmp_path):
    """A capture stamped 09:40:58 that arrived at 09:41:04 was not in hand at 09:40."""
    snaps = _minutes((9, 30), (9, 39), 99.0)
    snaps.append(S(at(9, 41, 4), 99.0, lag_s=6.0))          # snapshot_ts 09:40:58
    snaps += _minutes((9, 42), (11, 50), 99.0)
    _write_book(tmp_path, snaps)
    rp = _replay(tmp_path)
    assert _result(rp, "09:40").status == rc.STATUS_NO_SNAPSHOT
    assert _result(rp, "09:35").status == rc.STATUS_TRADED     # the control


def test_a_session_with_no_snapshot_in_the_clocks_minute_was_not_counted(tmp_path):
    """The recorder missed the 09:30 open on 1 Oct. That session is excluded and
    the exclusion is reported, not silently absent from the denominator."""
    _write_book(tmp_path, _minutes((9, 46), (11, 50), 99.0))
    rp = _replay(tmp_path)
    for clock in ("09:31", "09:35", "09:40"):
        assert _result(rp, clock).status == rc.STATUS_NO_SNAPSHOT
    assert _result(rp, "09:46").status == rc.STATUS_TRADED
    text = rc.render_report(rp)
    assert f"{rc.STATUS_NO_SNAPSHOT}: 1" in text


def test_a_snapshot_of_another_source_was_merged_into_the_open_clock_replay(tmp_path):
    """Only ``webull_chain`` rows are read. A Cboe or Nasdaq capture in the same
    minute is counted and ignored, never averaged in or preferred."""
    snaps = _minutes((9, 30), (9, 34), 99.0)
    snaps.append(S(at(9, 35, 2), 80.0, bid=0.30, ask=0.31, source="cboe_delayed"))
    snaps.append(S(at(9, 35, 30), 99.0))                      # the webull one
    snaps += _minutes((9, 36), (11, 50), 99.0)
    _write_book(tmp_path, snaps)
    rp = _replay(tmp_path)
    trade = _result(rp, "09:35").trade
    assert trade is not None
    assert trade.entered_at == at(9, 35, 30)
    assert trade.ask == pytest.approx(1.02)
    assert rp.foreign_snapshots == 1


# ------------------------------------------------------------------- the open
def test_two_opens_for_one_day_were_not_both_used(tmp_path):
    """28 Sep's 'official open' moved from 368.75 to 368.06 during the day.

    One open per date: the first reading is final. The other is a sensitivity
    line, not a second run, so one session still yields one result per clock.
    """
    _write_book(tmp_path, _minutes((9, 30), (11, 50), 99.0))
    logged = {DAY: [("ledger rationale", 100.0), ("ledger rationale", 99.2)]}
    rp = rc.replay_sessions(tmp_path, accounts=ACCOUNT, opens_file={},
                            logged_opens=logged)
    assert len([r for r in rp.results if r.clock == "09:35"]) == 1
    trade = _result(rp, "09:35").trade
    assert trade is not None and trade.official_open == pytest.approx(100.0)
    assert sum(r.status == rc.STATUS_TRADED for r in rp.results) == 4
    (line,) = rp.sensitivity
    assert "99.20" in line and "Not a second run" in line
    # at 99.2 the print of 99.0 is -0.20%: inside the threshold at every clock
    assert "09:35 (down -> no signal)" in line

    # a file reading outranks the log, and still only one is used
    rp2 = rc.replay_sessions(tmp_path, accounts=ACCOUNT, opens_file={DAY: 101.0},
                             logged_opens=logged)
    assert _result(rp2, "09:35").trade.official_open == pytest.approx(101.0)
    assert rp2.open_sources == {"opens file": 1}
    assert len(rp2.sensitivity) == 2


def test_choose_open_takes_the_first_reading_and_refuses_junk():
    used, others = rc.choose_open([("a", float("nan")), ("b", 368.75), ("c", 368.06),
                                   ("d", 368.75), ("e", 368.06)])
    assert used == ("b", 368.75)
    assert others == [("c", 368.06)]
    assert rc.choose_open([("a", 0.0), ("b", float("nan"))]) == (None, [])


def test_one_unloadable_session_stopped_the_whole_replay(tmp_path, monkeypatch):
    """One corrupt day must not turn into 'there is no research data'."""
    other = dt.date(2026, 9, 30)
    _write_book(tmp_path, _minutes((9, 30), (11, 50), 99.0))
    _write_book(tmp_path, _minutes((9, 30), (11, 50), 99.0, day=other), day=other)
    real = rc.load_day_book

    def flaky(root, day):
        if day == DAY:
            raise ValueError("a naive timestamp")
        return real(root, day)

    monkeypatch.setattr(rc, "load_day_book", flaky)
    accounts = [*ACCOUNT, rc.AccountPoint(at(9, 29, day=other), 900.0, 800.0)]
    rp = rc.replay_sessions(tmp_path, accounts=accounts,
                            opens_file={DAY: OPEN_PX, other: OPEN_PX}, logged_opens={})
    assert rp.days_replayed == [other]
    assert _result(rp, "09:35", other).status == rc.STATUS_TRADED
    assert any(str(DAY) in n and "could not be loaded" in n for n in rp.notes)
    assert "could not be loaded" in rc.render_report(rp)


def test_a_date_with_no_official_open_was_estimated(tmp_path):
    """Missing data never becomes invented data: no open, no signal, no trade."""
    _write_book(tmp_path, _minutes((9, 30), (11, 50), 99.0))
    rp = rc.replay_sessions(tmp_path, accounts=ACCOUNT, opens_file={}, logged_opens={})
    assert {r.status for r in rp.results} == {rc.STATUS_NO_OPEN}
    assert rp.open_sources == {"none": 1}


def test_a_session_with_no_buying_power_reading_was_given_a_budget(tmp_path):
    _write_book(tmp_path, _minutes((9, 30), (11, 50), 99.0))
    stale = [rc.AccountPoint(at(8, 0), 900.0, 800.0)]          # 90 minutes old
    rp = _replay(tmp_path, accounts=stale)
    assert {r.status for r in rp.results} == {rc.STATUS_NO_ACCOUNT}
    assert rc.account_at(ACCOUNT, at(9, 30)) is not None
    assert rc.account_at(ACCOUNT, at(9, 29) - dt.timedelta(seconds=1)) is None
    with pytest.raises(ValueError):
        rc.account_at(ACCOUNT, dt.datetime(2026, 9, 29, 9, 30))


# ------------------------------------------------------------ the sample floor
def _trade(day_offset: int, pnl45: float | None, *, pess45: float | None = 1.0,
           open_source: str | None = None, clock: str = "09:31"):
    """A finished trade. Its open comes from the operator's file unless said."""
    leg = rc.Leg
    return rc.Trade(
        day=dt.date(2026, 9, 1) + dt.timedelta(days=day_offset), clock=clock,
        direction="down", move=-0.01, official_open=100.0, underlying=99.0,
        symbol=PUT, delta=-0.3, ask=1.02, bid=1.00, budget=200.0,
        entered_at=at(9, 31, 5),
        base={h: leg(pnl45 if h == 45 else 1.0, 1.0) for h in rc.HOLDS_MIN},
        pess={h: leg(pess45 if h == 45 else 1.0, 1.0) for h in rc.HOLDS_MIN},
        open_source=open_source or rc.OPEN_FROM_FILE)


def _replay_of(trades: list) -> object:
    results = [rc.ClockResult(t.day, t.clock, rc.STATUS_TRADED, t) for t in trades]
    return rc.Replay(results=results, days_on_disk=len(trades),
                     days_replayed=sorted({t.day for t in trades}),
                     days_without_snapshots=[],
                     foreign_snapshots=0, undated_snapshots=0, unreadable_files=0,
                     open_sources=rc.Counter(t.open_source for t in trades),
                     sensitivity=[], notes=[], cfg=rc.rule_config())


def test_the_open_clock_replay_published_a_statistic_below_thirty_sessions():
    """Below the floor there is no mean and no interval to misread as a finding."""
    assert MIN_SAMPLE == 30
    below = [float(v) for v in range(1, MIN_SAMPLE)]               # 29 winners
    s = rc.summarise(below)
    assert s.insufficient and s.mean is None and s.interval is None
    assert s.n == 29 and s.wins == 29 and s.total == pytest.approx(sum(below))

    at_floor = rc.summarise([float(v) for v in range(1, MIN_SAMPLE + 1)])
    assert not at_floor.insufficient
    assert at_floor.mean is not None and at_floor.interval is not None
    assert at_floor.interval[0] <= at_floor.mean <= at_floor.interval[1]

    text = rc.render_report(_replay_of([_trade(i, 5.0) for i in range(29)]))
    clock_block = text.split("CLOCK 09:31")[1].split("CLOCK 09:35")[0]
    assert "INSUFFICIENT (n=29 < 30)" in clock_block
    assert "bootstrap interval" not in clock_block
    assert "mean +" not in clock_block
    assert "rule check (informational): INSUFFICIENT" in clock_block

    full = rc.render_report(_replay_of([_trade(i, 5.0 + (i % 3)) for i in range(30)]))
    assert "95% session-bootstrap interval" in full.split("CLOCK 09:31")[1]


def test_the_promotion_rule_was_satisfied_by_one_good_half():
    """A pooled edge that lives in one half of the sample is not an edge."""
    pess_ok = 1.0
    both = [_trade(i, 5.0 + (i % 3), pess45=pess_ok) for i in range(30)]
    assert rc.promotion_check(both)[0] == "rule satisfied"

    # first half strongly positive, second half strongly negative; pooled mean > 0
    lopsided = ([_trade(i, 40.0 + (i % 3)) for i in range(15)]
                + [_trade(15 + i, -3.0 - (i % 3)) for i in range(15)])
    verdict, reason = rc.promotion_check(lopsided)
    assert verdict == "no edge shown" and "second half" in reason

    # the pessimistic arm must also be above zero
    verdict, reason = rc.promotion_check(
        [_trade(i, 5.0 + (i % 3), pess45=-1.0) for i in range(30)])
    assert verdict == "no edge shown" and "pessimistic" in reason

    # below the floor it does not conclude at all
    assert rc.promotion_check(both[:29])[0] == "INSUFFICIENT"
    assert "no edge" not in rc.render_report(_replay_of(both[:29])).split(
        "Promotion rule")[0].split("CLOCK 09:31")[1].split("CLOCK 09:35")[0]


def test_an_insufficient_run_can_never_exit_zero(tmp_path, capsys):
    """An exit code is read by things that do not read banners."""
    src = _SCRIPT.read_text()
    assert "INSUFFICIENT_EXIT = 4" in src
    main = next(n for n in ast.walk(ast.parse(src))
                if isinstance(n, ast.FunctionDef) and n.name == "main")
    zeros = [n for n in ast.walk(main) if isinstance(n, ast.Return)
             and isinstance(n.value, ast.Constant) and n.value.value == 0]
    assert len(zeros) == 1, "only the at-or-above-floor path may return 0"

    # end to end: a book, a read-only ledger, the open from the drive's own rationale
    _write_book(tmp_path / "pq", _minutes((9, 30), (11, 50), 99.0))
    ledger = tmp_path / "ledger.sqlite3"
    con = sqlite3.connect(ledger)
    con.execute("create table account_snapshot (as_of text, equity real, "
                "buying_power real)")
    con.execute("create table decision (decision_id integer, as_of text, action text, "
                "rationale text)")
    con.execute("insert into account_snapshot values (?, 900.0, 800.0)",
                (at(9, 29).isoformat(),))
    con.execute("insert into decision values (1, ?, 'buy', ?)", (
        at(9, 46).isoformat(),
        "opening drive -1.00% from the open: -1.00% from the 100.00 open clears "
        "+/-0.30% on a bar 3.0 minutes old"))
    con.commit()
    con.close()
    code = rc.main(["--parquet", str(tmp_path / "pq"), "--sqlite", str(ledger)])
    out = capsys.readouterr().out
    assert code == rc.INSUFFICIENT_EXIT == 4
    assert "ledger rationale 1" in out
    assert "INSUFFICIENT (n=1 < 30)" in out
    assert "VERDICT: INSUFFICIENT" in out

    empty = rc.main(["--parquet", str(tmp_path / "nothing"), "--sqlite", str(ledger)])
    assert empty == rc.INSUFFICIENT_EXIT
    assert "NO FINDING" in capsys.readouterr().out


# ------------------------------------------------------------- off the path
def test_the_open_clock_replay_opened_the_ledger_for_writing(tmp_path, monkeypatch):
    """A study must not be able to write the ledger it is measuring."""
    ledger = tmp_path / "ledger.sqlite3"
    con = sqlite3.connect(ledger)
    con.execute("create table account_snapshot (as_of text, equity real, "
                "buying_power real)")
    con.execute("create table decision (decision_id integer, as_of text, action text, "
                "rationale text)")
    con.commit()
    con.close()
    seen: list[str] = []
    real = sqlite3.connect

    def spy(target, *a, **kw):
        seen.append(str(target))
        return real(target, *a, **kw)

    monkeypatch.setattr(rc.sqlite3, "connect", spy)
    rc.read_ledger(ledger)
    assert seen, "the ledger was never opened"
    assert all("mode=ro" in s for s in seen), seen

    # and a write through that connection is refused by the database itself
    con = rc._ro_connect(ledger)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("insert into account_snapshot values ('x', 1, 1)")
    con.close()


def test_the_open_clock_replay_can_reach_a_trading_adapter():
    """Nothing built from data keys may be able to trade."""
    tree = ast.parse(_SCRIPT.read_text())
    modules = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            modules.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            modules.add(n.module)
            modules.update(f"{n.module}.{a.name}" for a in n.names)
    forbidden = ("tbot.broker", "tbot.app", "webull", "TradeClient")
    bad = sorted(m for m in modules if any(f in m for f in forbidden))
    assert not bad, f"the replay imports a path that can place an order: {bad}"
    assert "TradeClient" not in _SCRIPT.read_text()


def test_the_open_clock_replay_is_actually_called_by_something():
    """A component that is built, tested and never called is not a feature.

    The call path is traced from ``main`` rather than assumed, and the rule is
    imported rather than defined here: a local ``select_contract`` is the second
    copy this protocol exists to forbid.
    """
    src = _SCRIPT.read_text()
    tree = ast.parse(src)

    defined = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    for name in ("select_contract", "OptionQuote", "iter_book_snapshots",
                 "load_option_book", "drive_budget"):
        assert name not in defined, f"{name} is copied into the script, not imported"
    imported = {a.name for n in tree.body if isinstance(n, ast.ImportFrom)
                for a in n.names}
    assert {"select_contract", "OptionQuote", "iter_book_snapshots",
            "load_option_book"} <= imported

    calls: dict[str, set[str]] = {}
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        names = set()
        for c in ast.walk(fn):
            if isinstance(c, ast.Call):
                if isinstance(c.func, ast.Name):
                    names.add(c.func.id)
                elif isinstance(c.func, ast.Attribute):
                    names.add(c.func.attr)
        calls[fn.name] = names

    reachable: set[str] = set()
    frontier = ["main"]
    while frontier:
        cur = frontier.pop()
        if cur in reachable:
            continue
        reachable.add(cur)
        frontier.extend(calls.get(cur, ()))
    for name in ("replay_sessions", "render_report", "read_ledger", "load_opens_file",
                 "choose_open", "sensitivity_line", "load_day_book", "clock_index",
                 "read_signal", "entry_budget", "pick_contract", "select_contract",
                 "iter_book_snapshots", "load_option_book", "value_exit",
                 "summarise", "bootstrap_interval", "promotion_check"):
        assert name in reachable, f"nothing on the path from main() reaches {name}"


# ----------------------------------- recording gaps: the branches nobody guarded
def _exit_book(root: Path, *, snapshots_after_entry: list[S]) -> Path:
    """Quiet until 09:54 at bid 1.00 / ask 1.02, then whatever the test builds."""
    snaps = _minutes((9, 30), (9, 54), 99.0, bid=1.00, ask=1.02) + snapshots_after_entry
    return _write_book(root, snaps)


def _exit_leg(root: Path, hold: int = 15, arm: str = "base"):
    """The 09:40 entry (bought at the 1.02 ask) and one leg of it."""
    trade = _result(_replay(root), "09:40").trade
    assert trade is not None and trade.ask == pytest.approx(1.02)
    return getattr(trade, arm)[hold]


def test_an_exit_with_the_contract_absent_was_valued_at_zero(tmp_path):
    """The put is missing from the exit snapshot and the next three.

    A contract that is not quoted has no price. Valued at zero it is a total loss
    that no one saw; carried to the first snapshot that quotes it again it is a
    price from an hour that did not exist. The exit is unresolved.
    """
    after = (_minutes((9, 55), (9, 58), 99.0, bid=1.30, ask=1.32, occs=(CALL,))
             + _minutes((9, 59), (11, 59), 99.0, bid=1.30, ask=1.32))
    _exit_book(tmp_path, snapshots_after_entry=after)
    leg = _exit_leg(tmp_path)
    assert leg.pnl is None and leg.exit_bid is None, f"an absent contract was priced: {leg}"
    assert "absent" in leg.why and "not counted as zero" in leg.why


def test_the_exit_search_for_an_absent_contract_went_on_past_three_snapshots(tmp_path):
    """The documented fallback is the exit snapshot plus three more, not 'until found'.

    Absent for three snapshots and back on the fourth is used, and says so. Four
    absent is unresolved (the test above); a search that never stops would find
    a bid an hour later and call it the exit.
    """
    after = (_minutes((9, 55), (9, 57), 99.0, bid=1.30, ask=1.32, occs=(CALL,))
             + _minutes((9, 58), (11, 59), 99.0, bid=1.30, ask=1.32))
    _exit_book(tmp_path, snapshots_after_entry=after)
    leg = _exit_leg(tmp_path)
    assert leg.exit_bid == pytest.approx(1.30)
    assert leg.pnl == pytest.approx((1.30 - 1.02) * 100 - 0.12)
    assert "+3 snapshot" in leg.why


def test_an_exit_with_a_missing_bid_was_read_as_a_zero_bid(tmp_path):
    """Unknown is not zero: a quote with no bid is not a quote with a bid of 0.00."""
    after = [S(at(9, 55, 5), 99.0, bid=None, ask=1.32),
             *_minutes((9, 56), (11, 59), 99.0, bid=1.30, ask=1.32)]
    _exit_book(tmp_path, snapshots_after_entry=after)
    leg = _exit_leg(tmp_path)
    assert leg.exit_bid == pytest.approx(1.30), f"a missing bid became {leg.exit_bid}"
    assert leg.pnl == pytest.approx((1.30 - 1.02) * 100 - 0.12)
    assert "+1 snapshot" in leg.why


def test_a_recorded_bid_of_zero_was_dropped_as_if_it_were_missing(tmp_path):
    """The converse: a bid the venue quoted at 0.00 is a price, valued at zero and flagged."""
    after = [S(at(9, 55, 5), 99.0, bid=0.0, ask=1.32),
             *_minutes((9, 56), (11, 59), 99.0, bid=1.30, ask=1.32)]
    _exit_book(tmp_path, snapshots_after_entry=after)
    leg = _exit_leg(tmp_path)
    assert leg.exit_bid == pytest.approx(0.0)
    assert leg.pnl == pytest.approx((0.0 - 1.02) * 100 - 0.12)
    assert "bid is 0" in leg.why


def test_an_absent_contract_was_searched_for_across_a_recording_hole(tmp_path):
    """Absent at the exit snapshot, then ten minutes of nothing, then a bid.

    The first snapshot after the hole is not the next snapshot, it is a different
    moment. The search stops at the hole and the exit is unresolved.
    """
    after = [S(at(9, 55, 5), 99.0, bid=1.30, ask=1.32, occs=(CALL,)),
             *_minutes((10, 5), (11, 59), 99.0, bid=1.30, ask=1.32)]
    _exit_book(tmp_path, snapshots_after_entry=after)
    leg = _exit_leg(tmp_path)
    assert leg.pnl is None, f"the search walked across a recording hole: {leg}"
    assert "absent" in leg.why


def test_a_delayed_exit_was_taken_across_a_recording_hole(tmp_path):
    """The pessimistic sale is one snapshot later; ten minutes later is not a delay."""
    snaps = _minutes((9, 30), (10, 26), 99.0) + _minutes((10, 36), (11, 59), 99.0)
    _write_book(tmp_path, snaps)
    trade = _result(_replay(tmp_path), "09:40").trade
    assert trade is not None
    assert trade.base[45].pnl is not None                   # the control: 10:25 is fine
    assert trade.pess[15].pnl is not None                   # and a short hold is fine
    leg = trade.pess[45]                                    # nominal 10:26:05, +1 = 10:36:05
    assert leg.pnl is None, f"a delay across a recording hole was priced: {leg}"
    assert "recording gap" in leg.why


def test_a_delayed_entry_was_priced_across_a_recording_hole(tmp_path):
    """One snapshot of entry delay that lands ten minutes later is not one snapshot."""
    snaps = _minutes((9, 30), (9, 46), 99.0) + _minutes((9, 56), (11, 59), 99.0)
    _write_book(tmp_path, snaps)
    trade = _result(_replay(tmp_path), "09:46").trade
    assert trade is not None
    assert trade.base[15].pnl is not None                    # the control
    for hold in rc.HOLDS_MIN:
        assert trade.pess[hold].pnl is None, trade.pess[hold]
        assert "delayed entry" in trade.pess[hold].why


def test_the_pessimistic_entry_was_priced_on_a_contract_nobody_quoted(tmp_path):
    """The delayed entry needs the contract quoted, with an ask, at the later snapshot."""
    snaps = [*_minutes((9, 30), (9, 40), 99.0),
             S(at(9, 41, 5), 99.0, occs=(CALL,)),
             *_minutes((9, 42), (11, 59), 99.0)]
    _write_book(tmp_path, snaps)
    trade = _result(_replay(tmp_path), "09:40").trade
    assert trade is not None and trade.base[45].pnl is not None
    for hold in rc.HOLDS_MIN:
        assert trade.pess[hold].pnl is None
        assert "not quoted" in trade.pess[hold].why


# ------------------------------------ the glue between the book and the drive's rule
def test_the_open_clock_threshold_was_not_the_drives_point_three_percent(tmp_path):
    """The signal is 0.30% from the open, at the boundary and a tick either side.

    The unit that decides is ``rule_config``'s threshold and ``read_signal``; a
    0.20% or 0.50% threshold in either place trades other mornings. The exact
    boundary fires (``_MOVE_EPS`` forgives the float).
    """
    assert rc.rule_config()["opening_drive_move_threshold"] == 0.003
    cases = [(99.75, rc.STATUS_INSIDE), (100.25, rc.STATUS_INSIDE),
             (99.65, rc.STATUS_TRADED), (100.35, rc.STATUS_TRADED),
             (99.70, rc.STATUS_TRADED), (100.30, rc.STATUS_TRADED)]
    for price, expected in cases:
        root = tmp_path / f"p{price}"
        _write_book(root, _minutes((9, 30), (11, 59), price))
        assert _result(_replay(root), "09:35").status == expected, price


@pytest.mark.parametrize("days_out", [1, 45])
def test_the_open_clock_replay_chose_expiries_as_of_the_wrong_date(tmp_path, days_out):
    """The drive counts days to expiry from the session's own Eastern date.

    A contract expiring tomorrow is 1 day out, the shortest the drive accepts; one
    expiring in 45 days is the longest. Counting from the day after (or before)
    moves them out of the window.
    """
    expiry = DAY + dt.timedelta(days=days_out)
    _write_book(tmp_path, _minutes((9, 30), (11, 59), 99.0, expiry=expiry))
    assert _result(_replay(tmp_path), "09:35").status == rc.STATUS_TRADED


@pytest.mark.parametrize("days_out", [0, 46])
def test_the_open_clock_replay_bought_an_expiry_outside_the_window(tmp_path, days_out):
    """The converse, so the pair above can tell a shifted date from a loose window."""
    expiry = DAY + dt.timedelta(days=days_out)
    _write_book(tmp_path, _minutes((9, 30), (11, 59), 99.0, expiry=expiry))
    assert _result(_replay(tmp_path), "09:35").status == rc.STATUS_NO_CONTRACT


def test_the_open_clock_replay_bought_a_contract_the_budget_could_not_afford(tmp_path):
    """R2's cap is 25% of buying power: $200 on $800. A $210 contract is refused.

    Between R2's cap and the lab's own $250 ceiling, where only a budget that
    was loosened, or taken from equity ($900 -> $225), would buy it.
    """
    pricey = {"bid": 2.08, "ask": 2.10}
    root = tmp_path / "bp800"
    _write_book(root, _minutes((9, 30), (11, 59), 99.0, **pricey))
    refused = _replay(root, accounts=[rc.AccountPoint(at(9, 29), 900.0, 800.0)])
    assert _result(refused, "09:35").status == rc.STATUS_NO_CONTRACT
    assert _result(refused, "09:35").trade is None

    # the control: the same book on an account whose cap is $250 buys it
    rich = _replay(root, accounts=[rc.AccountPoint(at(9, 29), 1100.0, 1000.0)])
    trade = _result(rich, "09:35").trade
    assert trade is not None and trade.budget == pytest.approx(250.0)
    assert trade.ask == pytest.approx(2.10)


def test_the_budget_of_a_replayed_entry_is_the_one_it_was_decided_on(tmp_path):
    """The trade records the budget the pick was made under: 25% of buying power."""
    _write_book(tmp_path, _minutes((9, 30), (11, 59), 99.0))
    trade = _result(_replay(tmp_path), "09:35").trade
    assert trade is not None
    assert trade.budget == pytest.approx(0.25 * 800.0)


def test_the_open_clock_replay_assumed_open_interest_it_did_not_have(tmp_path):
    """Thin open interest and unknown open interest are both refused, never assumed."""
    control = tmp_path / "ok"
    _write_book(control, _minutes((9, 30), (11, 59), 99.0, oi=500.0))
    assert _result(_replay(control), "09:35").status == rc.STATUS_TRADED
    for label, oi in (("thin", 50.0), ("unknown", None)):
        root = tmp_path / label
        _write_book(root, _minutes((9, 30), (11, 59), 99.0, oi=oi))
        assert _result(_replay(root), "09:35").status == rc.STATUS_NO_CONTRACT, label


def test_the_open_clock_replay_read_a_missing_theta_as_a_number(tmp_path):
    """A missing theta stays missing, so the drive charges it the assumed decay.

    Both through the conversion and through the whole replay: a NaN theta passes
    every comparison in the drive's decay test, and a zero is silently the
    permissive reading the drive was built to refuse.
    """
    bq = BookQuote(
        occ_symbol=PUT, snapshot_key="k", taken_at=at(9, 35), source="webull_chain",
        expiry=EXPIRY, right="P", strike=335.0, bid=1.0, ask=1.02, bid_size=10.0,
        ask_size=10.0, recorded_mid=None, theta=None, delta=-0.3)
    assert rc.to_option_quote(bq, {"open_interest": 500.0}).theta is None

    root = tmp_path / "no-theta"
    _write_book(root, _minutes((9, 30), (11, 59), 99.0, theta=None))
    assert _result(_replay(root), "09:35").status == rc.STATUS_NO_CONTRACT


# --------------------------------------------------------- the promotion verdict
def test_the_promotion_rule_was_satisfied_without_a_lower_bound_above_zero():
    """A positive mean whose 95% interval reaches below zero is not an edge.

    Thirty fixed draws with mean +$10.20 and standard deviation $30: standard
    error $5.5, so the 95% lower bound is -$1.06 while a 90% bound is +$0.93.
    Dropping the lower-bound condition, or quietly using a 90% interval, passes
    this sample (a two-point sample would not do: its bootstrap means move in
    steps of $2 and 90% and 95% land on the same step).
    """
    z = [0.505, 0.867, 0.17, -0.58, -0.049, -0.702, 0.577, 2.134, -0.095, -0.251,
         1.099, 0.938, 0.632, -0.628, 0.468, 1.349, -1.131, -0.053, -1.809, -1.065,
         -1.736, 0.218, -1.038, 0.834, 0.694, 0.276, -2.557, -0.152, 0.445, 0.641]
    noisy = [_trade(i, round(10.2 + 30.0 * v, 2)) for i, v in enumerate(z)]
    lo95 = rc.bootstrap_interval([t.base[45].pnl for t in noisy])[0]
    lo90 = rc.bootstrap_interval([t.base[45].pnl for t in noisy], level=0.90)[0]
    assert lo95 < -0.5 and lo90 > 0.5, "the fixture no longer separates 90% from 95%"
    verdict, reason = rc.promotion_check(noisy)
    assert verdict == "no edge shown", (verdict, reason)
    assert reason.startswith("whole sample") and "lower bound" in reason, reason


def test_the_promotion_halves_were_split_in_the_order_trades_arrived():
    """The halves are by date. Handed over in any order, a sample splits the same way.

    Fifteen early sessions at +$40 and fifteen late sessions at -$4, interleaved
    on the way in. Split by arrival the halves are alike and both pass; split by
    date the second half is the losing one.
    """
    early = [_trade(i, 40.0 + (i % 3)) for i in range(15)]
    late = [_trade(15 + i, -3.0 - (i % 3)) for i in range(15)]
    interleaved = [t for pair in zip(early, late, strict=True) for t in pair]
    verdict, reason = rc.promotion_check(interleaved)
    assert verdict == "no edge shown" and "second half" in reason, (verdict, reason)
    assert rc.promotion_check(early + late) == (verdict, reason)
    assert rc.promotion_check(list(reversed(early + late))) == (verdict, reason)


def test_the_pessimistic_arm_was_judged_on_fewer_than_thirty_sessions():
    """Thirty base sessions with 29 resolved pessimistic ones is not a pessimistic check.

    The sample passes every other condition; the pessimistic arm has one
    unresolved session, so it cannot be called above zero.
    """
    good = [_trade(i, 5.0 + (i % 3)) for i in range(29)]
    one_short = [*good, _trade(29, 5.0, pess45=None)]
    verdict, reason = rc.promotion_check(one_short)
    assert verdict == "INSUFFICIENT", (verdict, reason)
    assert "pessimistic arm has 29" in reason
    # the control: with the thirtieth resolved the same sample is satisfied
    assert rc.promotion_check([*good, _trade(29, 5.0)])[0] == "rule satisfied"


def test_the_base_floor_of_the_promotion_check_was_hidden_behind_the_pessimistic_one():
    """Twenty-nine of both: the verdict must say it is the base arm that is short."""
    both = [_trade(i, 5.0 + (i % 3)) for i in range(29)]
    verdict, reason = rc.promotion_check(both)
    assert verdict == "INSUFFICIENT"
    assert reason.startswith("29 resolved session(s) at 45 minutes"), reason


def test_the_bootstrap_interval_was_not_a_ninety_five_percent_interval():
    """The default level is 95%: the interval of the mean of 1..30 is about 15.5 +/- 3.1.

    Analytic: the standard error is sd/sqrt(n) = 8.66/5.48 = 1.58, so the 2.5th
    and 97.5th percentiles sit near 15.5 -/+ 1.96 x 1.58 = 12.4 and 18.6.
    """
    values = [float(v) for v in range(1, 31)]
    lo, hi = rc.bootstrap_interval(values)
    assert lo == pytest.approx(12.4, abs=0.2) and hi == pytest.approx(18.6, abs=0.2)
    assert (lo, hi) == rc.bootstrap_interval(values), "the same sample printed two intervals"
    narrow = rc.bootstrap_interval(values, level=0.5)
    assert narrow[1] - narrow[0] < (hi - lo) / 2


# ---------------------------------------- the open that the drive selected for us
def test_the_promotion_rule_was_satisfied_on_a_sample_the_drive_selected():
    """A rationale-sourced open exists only on days the drive later fired.

    A session whose move faded before 09:46 has no logged open and is dropped, so
    the sessions that remain are those where the move persisted: a look-ahead
    that flatters every early clock. The rule cannot be called satisfied on such
    a sample, whatever its numbers.
    """
    good = [_trade(i, 5.0 + (i % 3), open_source=rc.OPEN_FROM_FILE) for i in range(30)]
    assert rc.promotion_check(good)[0] == "rule satisfied"

    chosen = [_trade(i, 5.0 + (i % 3), open_source=rc.OPEN_FROM_LEDGER)
              for i in range(30)]
    verdict, reason = rc.promotion_check(chosen)
    assert verdict == "withheld", (verdict, reason)
    assert "selected" in reason and "--opens" in reason

    # one selected session among thirty is enough: the sample is no longer unselected
    mixed = [*good[:29], chosen[29]]
    assert rc.promotion_check(mixed)[0] == "withheld"

    # and a source the code does not know is treated as selected, never as clean
    unknown = [_trade(i, 5.0 + (i % 3), open_source="somewhere else") for i in range(30)]
    assert rc.promotion_check(unknown)[0] == "withheld"

    # a sample that fails the rule is still "no edge shown": nothing to withhold
    losing = [_trade(i, -5.0 - (i % 3), open_source=rc.OPEN_FROM_LEDGER)
              for i in range(30)]
    assert rc.promotion_check(losing)[0] == "no edge shown"
    # below the floor the answer is still INSUFFICIENT, not "withheld"
    assert rc.promotion_check(chosen[:29])[0] == "INSUFFICIENT"


def test_the_open_provenance_of_a_trade_was_lost_between_the_log_and_the_verdict(tmp_path):
    """Each trade carries where its open came from, from the log to the verdict."""
    _write_book(tmp_path, _minutes((9, 30), (11, 59), 99.0))
    from_log = rc.replay_sessions(tmp_path, accounts=ACCOUNT, opens_file={},
                                  logged_opens={DAY: [(rc.OPEN_FROM_LEDGER, 100.0)]})
    trade = _result(from_log, "09:35").trade
    assert trade is not None and trade.open_source == rc.OPEN_FROM_LEDGER
    from_file = _replay(tmp_path)                        # DAY: OPEN_PX in the opens file
    assert _result(from_file, "09:35").trade.open_source == rc.OPEN_FROM_FILE
    # and the report says it for the clock it is about, not only in the header
    text = rc.render_report(from_log)
    block = text.split("CLOCK 09:35")[1].split("CLOCK 09:40")[0]
    assert "opens in this sample" in block and f"{rc.OPEN_FROM_LEDGER} 1" in block


def _full_replay(source: str):
    """Thirty good sessions at every clock, so every clock is at the sample floor."""
    return _replay_of([_trade(i, 5.0 + (i % 3), open_source=source, clock=c)
                       for c in rc.CLOCKS for i in range(30)])


def test_a_run_at_the_floor_on_selected_opens_exited_zero(tmp_path, monkeypatch, capsys):
    """Exit 0 means 'every clock is at the floor and the opens were not selected'."""
    _write_book(tmp_path / "pq", _minutes((9, 30), (11, 59), 99.0))
    args = ["--parquet", str(tmp_path / "pq"), "--sqlite", str(tmp_path / "none.sqlite3")]

    monkeypatch.setattr(rc, "replay_sessions",
                        lambda *a, **k: _full_replay(rc.OPEN_FROM_FILE))
    assert rc.main(args) == 0
    out = capsys.readouterr().out
    assert "rule satisfied" in out and "VERDICT: every clock" in out

    monkeypatch.setattr(rc, "replay_sessions",
                        lambda *a, **k: _full_replay(rc.OPEN_FROM_LEDGER))
    code = rc.main(args)
    out = capsys.readouterr().out
    assert code == rc.SELECTED_EXIT != 0
    assert "rule satisfied" not in out
    assert "VERDICT: WITHHELD" in out and "--opens" in out


# ------------------------------------------------------------- off the path, at runtime
def test_the_open_clock_replay_loaded_a_trading_adapter_at_runtime():
    """The static import check cannot see a transitive import; a fresh interpreter can.

    ``tbot.broker.base`` and ``tbot.broker.fees`` come in through the drive's own
    imports and are data types. Any adapter, the application, or a brokerage SDK
    in the module table is a path that can place an order.
    """
    code = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('replay_probe', {str(_SCRIPT)!r})\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "sys.modules['replay_probe'] = mod\n"
        "spec.loader.exec_module(mod)\n"
        "print('\\n'.join(sorted(sys.modules)))\n")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         check=True, timeout=120)
    loaded = set(run.stdout.split())
    assert "replay_probe" in loaded
    brokers = {m for m in loaded if m.startswith("tbot.broker")}
    assert brokers <= {"tbot.broker", "tbot.broker.base", "tbot.broker.fees"}, sorted(brokers)
    assert "tbot.app" not in loaded and "tbot.engine" not in loaded
    sdk = sorted(m for m in loaded if m.split(".")[0] in ("webull", "alpaca", "ib_insync"))
    assert not sdk, f"a brokerage SDK is loaded by the replay: {sdk}"
