"""The cost-alternatives shadow ledger (``tbot.research.cost_alternatives`` and
``scripts/cost_alternatives_report.py``).

Every test here is named after a mistake, and each was proved by reinstating that
mistake and watching the named test fail. A test that passes both ways is
decoration and worse than none.

Nothing here uses the network, a broker, a model or the live ledger. The real
entries come from ``fixtures/cost_alternatives_snapshots.json`` (the bot's own
recorded ``webull_chain`` rows for the two sessions 28 and 29 Sep 2026), and the
expected figures are the ones the research brief computed from the raw parquet
with no shared code: single +4.88, spread on the pick +15.76 and budget-matched
spread +35.76 for the 28 Sep 09:47 entry at its real exit; -44.12 / -25.24 /
-41.24 for the 29 Sep 09:47 entry.
"""

from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import functools
import importlib.util
import json
import math
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET
from tbot.research import cost_alternatives as ca
from tbot.research.option_book_replay import BookQuote
from tbot.shadow_learning.compute.opening_drive import DriveReading, select_contract
from tbot.storage.option_book import DIR_NAME, SCHEMA
from tbot.storage.roundtrips import RoundTrip
from tests.legacy_caps import LEGACY_CAPS
from tests.legacy_cost_gate import LEGACY_COST_GATE
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cost_alternatives_report.py"
MODULE = ROOT / "src" / "tbot" / "research" / "cost_alternatives.py"
FIXTURE = Path(__file__).parent / "fixtures" / "cost_alternatives_snapshots.json"
UTC = dt.UTC
# Judged at the cost gate the research brief's figures were struck at (multiple 10, no tier): the
# subject here is the replay's arithmetic to the cent on recorded rows, and the shipped gate
# removes one of the recorded picks before the ranking (QUICK-PROFIT-2), which is the live
# drive's behaviour and has its own tests. See tests/legacy_cost_gate.py.
# ... and at the two-hour entry decay horizon the recorded entries were decided under (13 Oct 2026
# made the shipped one the ladder's one hour; the figures above are quoted on the 65% ceiling).
CFG = {**load_config({}), **LEGACY_COST_GATE, **LEGACY_CAPS, **LEGACY_ENTRY_HORIZON}


def _load_script():
    spec = importlib.util.spec_from_file_location("cost_alternatives_report", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["cost_alternatives_report"] = mod
    spec.loader.exec_module(mod)
    return mod


car = _load_script()


# ------------------------------------------------------------ the real fixture
def _ts(text: str | None) -> dt.datetime | None:
    return None if text is None else dt.datetime.fromisoformat(text)


def _decode(block: dict) -> list[dict]:
    return [{**block["common"], **dict(zip(block["fields"], row, strict=True))}
            for row in block["rows"]]


def _book_quote(r: dict) -> BookQuote:
    return BookQuote(
        occ_symbol=r["occ_symbol"], snapshot_key=r["snapshot_key"],
        taken_at=_ts(r["snapshot_ts"]), source=r["source"],
        expiry=dt.date.fromisoformat(r["expiry"]), right=r["right"], strike=r["strike"],
        bid=r["bid"], ask=r["ask"], bid_size=r["bid_size"], ask_size=r["ask_size"],
        recorded_mid=r["mid"], theta=r["theta"], delta=r["delta"],
        greeks_source=r["greeks_source"], spot=r["spot"],
        underlying_realtime=r["underlying_realtime"], data_age_s=r["data_age_s"],
        age_is_measured=r["age_is_measured"], assumed_delay_s=r["assumed_delay_s"],
        quote_age_s=r["quote_age_s"], field_sources=r["field_sources"],
        ingest_ts=_ts(r["ingest_ts"]))


def _leg(r: dict) -> ca.Leg:
    return ca.leg_from_book(_book_quote(r), r)


@dataclasses.dataclass
class Case:
    day: dt.date
    fill: dt.datetime
    rows: list[dict]
    chain: ca.ChainView
    series: dict[str, ca.LegSeries]


@functools.cache
def _cases() -> tuple[Case, ...]:
    data = json.loads(FIXTURE.read_text())
    out = []
    for c in data["cases"]:
        rows = _decode(c["snapshot"])
        legs: dict[str, list[ca.Leg]] = {}
        for r in _decode(c["series"]):
            legs.setdefault(r["occ_symbol"], []).append(_leg(r))
        out.append(Case(day=dt.date.fromisoformat(c["market_date"]), fill=_ts(c["fill_at"]),
                        rows=rows, chain=ca.chain_view(_leg(r) for r in rows),
                        series={k: ca.LegSeries(v) for k, v in legs.items()}))
    return tuple(out)


MON, TUE = 0, 1
REAL_EXIT = {MON: _ts("2026-09-28T15:47:25.074000+00:00"),
             TUE: _ts("2026-09-29T15:48:25.454000+00:00")}


def _structures(i: int):
    c = _cases()[i]
    return ca.build_structures(c.chain, right="P", asof=c.day, config=CFG)


def _price(i: int, name: str, t_exit: dt.datetime | None = None) -> ca.StructurePrice:
    c = _cases()[i]
    return ca.price_structure(_structures(i)[name], c.series, t_entry=c.fill,
                              t_exit=t_exit or REAL_EXIT[i])


# ------------------------------------------------------- 1 the drive's own rules
def _raw_chain(rows: list[dict]) -> ChainSnapshot:
    """The fixture's rows as ``OptionQuote`` without going through the module's adapter."""
    nan = float("nan")

    def f(v):
        return nan if v is None else v

    quotes = [OptionQuote(
        occ_symbol=r["occ_symbol"], root=r["root"], expiry=dt.date.fromisoformat(r["expiry"]),
        right=r["right"], strike=r["strike"], bid=f(r["bid"]), ask=f(r["ask"]),
        bid_size=r["bid_size"], ask_size=r["ask_size"], last=nan, volume=nan,
        open_interest=f(r["open_interest"]), iv=f(r["iv"]), delta=f(r["delta"]),
        gamma=f(r["gamma"]), theta=r["theta"], vega=f(r["vega"]),
        volume_known=False, open_interest_known=r["open_interest"] is not None,
        iv_known=r["iv"] is not None, vega_known=r["vega"] is not None) for r in rows]
    return ChainSnapshot(source="webull_chain", snapshot_ts=_ts(rows[0]["snapshot_ts"]),
                         ingest_ts=_ts(rows[0]["ingest_ts"]), spot=rows[0]["underlying_last"],
                         quotes=quotes)


def _drive(snapshot: ChainSnapshot, right: str, day: dt.date, budget: float, cfg=CFG):
    reading = DriveReading(at=snapshot.ingest_ts, fires=True, in_window=True,
                           direction="up" if right == "C" else "down", move=None,
                           session_open=None, last=None, why="test")
    return select_contract(snapshot, reading, asof=day, config=dict(cfg), budget=budget)


def test_the_alternatives_report_picked_with_its_own_copy_of_the_drive_rules(monkeypatch):
    """The pick is ``select_contract``, called. Not a second copy of its rules."""
    c = _cases()[MON]
    pick = functools.partial(ca.pick_at_budget, c.chain, asof=c.day, config=CFG)

    # the board's ground truth on the 28 Sep 09:46:55 snapshot
    assert pick(right="P", budget=ca.CONTROL_BUDGET_USD).occ_symbol == "TSLA260930P00352500"
    assert pick(right="P", budget=95.55).occ_symbol == "TSLA261002P00335000"   # what was bought

    # and equal to the drive's own function on an independently built chain, everywhere
    snapshot = _raw_chain(c.rows)
    for right in ("P", "C"):
        for budget in (60.0, 95.55, 191.0, 250.0):
            expect = _drive(snapshot, right, c.day, budget)
            got = pick(right=right, budget=budget)
            assert (got.occ_symbol if got else None) == (expect.occ_symbol if expect else None), \
                (right, budget)

    # the answer comes from the drive's function: replace it and the answer moves
    monkeypatch.setattr(ca, "select_contract", lambda *a, **k: None)
    assert pick(right="P", budget=191.0) is None
    monkeypatch.undo()

    # and it follows the drive's own bands, which a copy with the numbers typed in would not
    narrow = dict(CFG, single_leg_delta_max=0.15)
    assert pick(right="P", budget=191.0, config=narrow) is None or \
        pick(right="P", budget=191.0, config=narrow).abs_delta <= 0.15
    got = ca.pick_at_budget(c.chain, right="P", asof=c.day, budget=191.0, config=narrow)
    assert got is not None and got.abs_delta <= 0.15 and got.occ_symbol != "TSLA260930P00352500"

    # and no rule of the drive is restated in the module
    strings = {n.value for n in ast.walk(ast.parse(MODULE.read_text()))
               if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    for key in ("single_leg_delta_min", "single_leg_delta_max", "max_dte", "theta_budget",
                "min_open_interest", "max_spread_fraction", "min_premium"):
        assert key not in strings, f"{key} is restated in the module; it must come from the drive"


def test_the_adapter_disagreed_with_the_open_clock_replays_adapter():
    """Parity: two adapters from the same rows to ``OptionQuote`` must agree field by field."""
    spec = importlib.util.spec_from_file_location(
        "replay_open_clocks", ROOT / "scripts" / "replay_open_clocks.py")
    rc = importlib.util.module_from_spec(spec)
    sys.modules["replay_open_clocks"] = rc
    spec.loader.exec_module(rc)
    for r in _cases()[MON].rows:
        mine = ca.to_option_quote(_book_quote(r), r)
        theirs = rc.to_option_quote(_book_quote(r), r)
        # NaN != NaN, so compare the spelling of every field
        assert repr(mine) == repr(theirs), r["occ_symbol"]


def test_the_adapter_parity_check_compared_the_adapter_with_itself(monkeypatch):
    """The runtime guard compares the adapter's output with the RAW recorded row.

    Comparing ``option_quote(leg_from_book(q))`` with ``to_option_quote(q)`` is the same
    function twice and is true whatever the adapter does. Against the raw row, an adapter
    that turns an unknown into a zero, swaps a side or drops a field is caught.
    """
    rows = _cases()[MON].rows
    for r in rows:
        assert ca.adapter_mismatches(_book_quote(r), r) == [], r["occ_symbol"]
    assert any(r["delta"] is not None for r in rows)
    # a row with unknowns: they must arrive as unknown, which is a real adapter behaviour
    holey = dict(rows[0], open_interest=None, iv=None, vega=None, theta=None, bid_size=None)
    assert ca.adapter_mismatches(_book_quote(holey), holey) == []

    real = ca.option_quote

    def broken(**change):
        return lambda leg: dataclasses.replace(real(leg), **change)

    row = next(r for r in rows if r["bid"] and r["delta"] and r["open_interest"])
    q = _book_quote(row)
    for change, field in ((dict(bid=0.0), "bid"), (dict(ask=row["bid"]), "ask"),
                          (dict(delta=-row["delta"]), "delta"),
                          (dict(open_interest=float("nan")), "open_interest"),
                          (dict(theta=0.0), "theta"), (dict(strike=1.0), "strike"),
                          (dict(open_interest_known=False), "open_interest_known")):
        monkeypatch.setattr(ca, "option_quote", broken(**change))
        bad = ca.adapter_mismatches(q, row)
        assert bad and any(m.startswith(field) for m in bad), (change, bad)
    # a recorded unknown arriving as a number is also a mismatch, not only the reverse
    monkeypatch.setattr(ca, "option_quote", broken(theta=-0.5))
    assert any(m.startswith("theta") for m in ca.adapter_mismatches(_book_quote(holey), holey))


def test_a_broken_adapter_did_not_stop_the_report(tmp_path, monkeypatch, capsys):
    """If the quote the pick reads differs from the one recorded, the session is refused."""
    real = ca.option_quote
    monkeypatch.setattr(ca, "option_quote",
                        lambda leg: dataclasses.replace(real(leg), bid=0.0))
    code, out = _run(tmp_path, monkeypatch, [_trip()])
    printed = capsys.readouterr().out
    assert code == car.NOTHING_TO_RECORD_EXIT and not out.exists()
    assert "adapter parity broken" in printed and "bid:" in printed


# ------------------------------------------------------------- 2 a stale leg
def test_a_short_leg_quoted_minutes_ago_was_priced_as_if_fresh():
    c = _cases()[MON]
    real = c.chain.get("TSLA261002P00335000")            # the contract the bot bought
    short = ca.half_delta_short(c.chain, real, config=CFG)
    assert short.occ_symbol == "TSLA261002P00327500"
    assert short.quote_age_s == pytest.approx(236.59, abs=0.01)   # the 28 Sep 09:47 short at 237 s

    price = ca.price_structure(((real, 1), (short, -1)), c.series, t_entry=c.fill,
                               t_exit=REAL_EXIT[MON])
    assert price.priced
    assert not price.fresh
    assert price.stale_legs == (short.occ_symbol,)
    flagged = {"exits": {"real": {"priced": price.priced, "fresh": price.fresh,
                                  "pnl_usd": price.pnl_usd}}}
    assert ca.headline([flagged]) == []

    # a leg whose stamp is missing is not fresh either: unknown is not zero seconds
    unstamped = dataclasses.replace(short, quote_age_s=None)
    p2 = ca.price_structure(((real, 1), (unstamped, -1)), c.series, t_entry=c.fill,
                            t_exit=REAL_EXIT[MON])
    assert not p2.fresh

    # the control: the spread on the $191 pick has every leg inside 30 s at both ends
    good = _price(MON, "spread_on_191pick")
    assert good.fresh and good.stale_legs == ()
    assert ca.headline([{"exits": {"real": {"priced": True, "fresh": True,
                                            "pnl_usd": good.pnl_usd}}}])


def _aged(entry_age: float | None, exit_age: float | None) -> ca.StructurePrice:
    """One long leg bought and sold with the given venue-stamp ages at each end."""
    occ = "TSLA261002P00335000"
    t_out = T0 + dt.timedelta(minutes=60)
    series = {occ: ca.LegSeries([_mk(occ, 1.30, 1.40, at=t_out - dt.timedelta(seconds=10),
                                     age=exit_age)])}
    return ca.price_structure(((_mk(occ, 1.00, 1.10, at=T0, age=entry_age), 1),), series,
                              t_entry=T0 + dt.timedelta(seconds=5), t_exit=t_out)


@pytest.mark.parametrize("entry_age, exit_age, fresh", [
    (5.0, 5.0, True),
    (30.0, 30.0, True),              # exactly the threshold is still within it
    (30.5, 5.0, False),              # stale at the ENTRY only
    (5.0, 30.5, False),              # stale at the EXIT only
    (120.0, 5.0, False),             # two minutes old is not "fresh" however generous the limit
    (5.0, 120.0, False),
    (None, 5.0, False),              # unstamped at entry: unknown is not zero seconds
    (5.0, None, False),              # unstamped at exit
    (None, None, False),
])
def test_a_short_leg_quoted_minutes_ago_was_priced_as_if_fresh_each_end_each_rule(
        entry_age, exit_age, fresh):
    price = _aged(entry_age, exit_age)
    assert price.priced                                       # staleness flags, it never unprices
    assert price.fresh is fresh
    assert price.stale_legs == (() if fresh else ("TSLA261002P00335000",))


def test_the_freshness_threshold_is_the_measured_thirty_seconds():
    assert ca.FRESH_QUOTE_S == 30.0


# ------------------------------------------------- 3 one spread, not two
def _mk(occ: str, bid: float, ask: float, *, at: dt.datetime, delta: float = -0.2,
        age: float | None = 5.0, last: float = 100.0, ingest_lag: float = 3.0) -> ca.Leg:
    return ca.Leg(
        occ_symbol=occ, root="TSLA", right="P", strike=float(occ[-8:]) / 1000.0,
        expiry=dt.date(2026, 10, 2), source="webull_chain", snapshot_key=f"k@{at.isoformat()}",
        taken_at=at, ingest_ts=at + dt.timedelta(seconds=ingest_lag), bid=bid, ask=ask,
        bid_size=10.0, ask_size=10.0, delta=delta, theta=-0.2, vega=0.1, iv=0.45, gamma=0.01,
        open_interest=500.0, underlying_last=last, quote_age_s=age)


T0 = dt.datetime(2026, 9, 29, 14, 0, 0, tzinfo=UTC)         # 10:00 ET


def test_a_spread_was_priced_at_one_spread_instead_of_two():
    """Long at the ask in and the bid out; short at the bid in and the ask out; fees on both."""
    long_in, short_in = _mk("TSLA261002P00335000", 1.00, 1.10, at=T0), \
        _mk("TSLA261002P00327500", 0.40, 0.50, at=T0, delta=-0.1)
    t_out = T0 + dt.timedelta(minutes=60)
    seen = t_out - dt.timedelta(seconds=10)            # the rows the bot held a minute-ish earlier
    series = {
        "TSLA261002P00335000": ca.LegSeries([_mk("TSLA261002P00335000", 1.30, 1.40, at=seen,
                                                 last=99.0)]),
        "TSLA261002P00327500": ca.LegSeries([_mk("TSLA261002P00327500", 0.60, 0.70, at=seen,
                                                 delta=-0.1, last=99.0)]),
    }
    p = ca.price_structure(((long_in, 1), (short_in, -1)), series,
                           t_entry=T0 + dt.timedelta(seconds=5), t_exit=t_out)
    # ((1.30 - 1.10) + (0.40 - 0.70)) * 100 - 2 * (0.05 + 0.07)
    assert p.pnl_usd == pytest.approx(-10.24)
    assert p.fees_usd == pytest.approx(0.24)
    assert p.net_debit_usd == pytest.approx(70.0)            # 1.10 - 0.40
    # bid-ask crossed: each leg gives up its half-spread in and again out, $0.05 + $0.05 a share
    # on each of two legs = $20 a contract
    assert p.friction_ba_usd == pytest.approx(20.0)
    # the single on the long leg pays one spread and $0.12
    s = ca.price_structure(((long_in, 1),), series, t_entry=T0 + dt.timedelta(seconds=5),
                           t_exit=t_out)
    assert s.pnl_usd == pytest.approx((1.30 - 1.10) * 100 - 0.12)
    assert s.fees_usd == pytest.approx(0.12)

    # to the cent against the research brief's figures, computed from the raw parquet
    for i, want in ((MON, (4.88, 15.76, 35.76)), (TUE, (-44.12, -25.24, -41.24))):
        got = tuple(_price(i, n).pnl_usd for n in ca.STRUCTURES)
        assert got == pytest.approx(want, abs=0.005)
    assert _price(MON, "spread_on_191pick").fees_usd == pytest.approx(0.24)
    assert _price(MON, "single_191").fees_usd == pytest.approx(0.12)
    assert _price(MON, "spread_on_191pick").net_debit_usd == pytest.approx(100.0)
    assert _price(MON, "spread_budget_matched").net_debit_usd == pytest.approx(184.0)


# --------------------------------------------- 4 a hold the flatten cut short
def _hold_rec(day: dt.date, fill: dt.datetime, *, cut: bool, pnl: float, carry: float,
              structure: str = "single_191") -> dict:
    end = fill + dt.timedelta(minutes=120)
    ex = {"at": end.isoformat(), "cut_by_flatten": cut, "priced": True, "fresh": True,
          "pnl_usd": pnl, "stale_legs": [],
          "carry": {"pnl": pnl, "direction": pnl - carry, "carry": carry, "bid_ask": -3.0,
                    "fees": -0.12, "time_and_vol": carry + 3.12}}
    return {"key": f"{day}|{fill.isoformat()}|{structure}", "structure": structure,
            "status": "built", "market_date": day.isoformat(),
            "entry_fill_ts": fill.isoformat(), "net_delta": 0.2,
            "atm_iv": {"status": "insufficient"},
            "exits": {"real": {"at": end.isoformat(), "priced": True, "fresh": True,
                               "pnl_usd": pnl, "cut_by_flatten": None, "stale_legs": []},
                      "120": ex}}


def test_a_hold_cut_short_by_the_flatten_was_counted_as_a_full_hold():
    # the exit ladder flattens 20 minutes before the close: 15:40 ET on a normal day
    morning = dt.datetime(2026, 9, 29, 10, 0, tzinfo=ET)
    h = ca.hold_exit(morning, 120)
    assert not h.cut_by_flatten and h.at == morning + dt.timedelta(minutes=120)
    afternoon = dt.datetime(2026, 9, 29, 14, 30, tzinfo=ET)
    h = ca.hold_exit(afternoon, 120)
    assert h.cut_by_flatten and h.at == dt.datetime(2026, 9, 29, 15, 40, tzinfo=ET)
    # exactly at the flatten is a full hold; a minute past is not
    assert not ca.hold_exit(dt.datetime(2026, 9, 29, 13, 40, tzinfo=ET), 120).cut_by_flatten
    assert ca.hold_exit(dt.datetime(2026, 9, 29, 13, 41, tzinfo=ET), 120).cut_by_flatten
    # an early close comes from the calendar: 27 Nov 2026 closes at 13:00 and flattens at 12:40
    early = dt.datetime(2026, 11, 27, 11, 0, tzinfo=ET)
    assert not ca.hold_exit(early, 60).cut_by_flatten
    cut = ca.hold_exit(early, 105)
    assert cut.cut_by_flatten and cut.at == dt.datetime(2026, 11, 27, 12, 40, tzinfo=ET)
    with pytest.raises(ValueError):
        ca.hold_exit(dt.datetime(2026, 9, 29, 10, 0), 60)                 # naive
    with pytest.raises(ValueError):
        ca.hold_exit(dt.datetime(2026, 10, 3, 10, 0, tzinfo=ET), 60)      # a Saturday

    # the afternoon observation must not enter the 120-minute carry
    recs = [_hold_rec(dt.date(2026, 9, 29), morning.astimezone(UTC), cut=False, pnl=-10.0,
                      carry=-12.0),
            _hold_rec(dt.date(2026, 9, 29), afternoon.astimezone(UTC), cut=True, pnl=6.0,
                      carry=-1.0)]
    hold = ca.summarise(recs)["structures"]["single_191"]["holds"]["120"]
    assert hold["n_priced_fresh"] == 2
    assert hold["n_full_hold"] == 1 and hold["excluded_cut_by_flatten"] == 1
    assert hold["carry"]["n"] == 1
    assert hold["carry"]["mean"]["carry"] == pytest.approx(-12.0)   # not the average with -1
    assert hold["mean_pnl_usd"] == pytest.approx(-10.0)
    # the cut hold is not an observation of the 120-minute window, so it is not an
    # independent window either (the two do not overlap: counting it would make 2)
    assert hold["independent_n"] == 1


def test_a_hold_cut_short_by_the_flatten_entered_the_paired_difference():
    day = dt.date(2026, 9, 29)
    pairs = {  # fill (ET) -> (single cut, spread cut, single pnl, spread pnl)
        dt.datetime(2026, 9, 29, 10, 0, tzinfo=ET): (False, False, -10.0, 5.0),    # a clean pair
        dt.datetime(2026, 9, 29, 14, 30, tzinfo=ET): (True, True, 0.0, 50.0),      # both cut
        dt.datetime(2026, 9, 29, 11, 0, tzinfo=ET): (True, False, 0.0, 70.0),      # single cut
        dt.datetime(2026, 9, 29, 12, 0, tzinfo=ET): (False, True, 0.0, 90.0),      # spread cut
    }
    recs = []
    for fill, (single_cut, spread_cut, single_pnl, spread_pnl) in pairs.items():
        recs.append(_hold_rec(day, fill.astimezone(UTC), cut=single_cut, pnl=single_pnl,
                              carry=-3.0, structure="single_191"))
        recs.append(_hold_rec(day, fill.astimezone(UTC), cut=spread_cut, pnl=spread_pnl,
                              carry=-3.0, structure="spread_on_191pick"))
    paired = ca.summarise(recs)["paired_vs_single"]["spread_on_191pick"]
    assert paired["120"]["n_pairs"] == 1
    assert paired["120"]["mean_diff_usd"] == pytest.approx(15.0)      # 5 - (-10), nothing else
    # the real exit has no flatten to cut: all four pairs count there
    assert paired["real"]["n_pairs"] == 4


# ----------------------------------------------------- 5 a gap in the book
def test_a_gap_in_the_recorded_book_was_priced_from_a_later_snapshot():
    c = _cases()[TUE]
    series = c.series["TSLA261002P00337500"]
    gaps = [(b.ingest_ts - a.ingest_ts).total_seconds()
            for a, b in zip(series.rows, series.rows[1:], strict=False)]
    assert max(gaps) > 1000.0                                  # the 29 Sep 1,023 s outage
    # entry 7's 60-minute hold ends inside it: unpriced, never the snapshot after the gap
    t_exit = c.fill + dt.timedelta(minutes=60)
    p = ca.price_structure(_structures(TUE)["single_191"], c.series, t_entry=c.fill,
                           t_exit=t_exit)
    assert not p.priced and p.pnl_usd is None
    assert "no quote within" in p.reason
    assert series.rows[-1].ingest_ts > t_exit                  # a later snapshot did exist

    # synthetic: one row, a 1,023 s hole, the next row
    a, b = _mk("TSLA261002P00335000", 1.0, 1.1, at=T0), \
        _mk("TSLA261002P00335000", 2.0, 2.1, at=T0 + dt.timedelta(seconds=1023))
    s = ca.LegSeries([a, b])
    assert s.at(T0 + dt.timedelta(seconds=100)) is a
    assert s.at(T0 + dt.timedelta(seconds=500)) is None        # 497 s old: unpriced
    assert s.at(T0 + dt.timedelta(seconds=1030)) is b
    # a row ingested after the asked-for instant is not yet held, however good it looks
    late = _mk("TSLA261002P00335000", 9.0, 9.1, at=T0 + dt.timedelta(seconds=10),
               ingest_lag=60.0)
    assert ca.LegSeries([late]).at(T0 + dt.timedelta(seconds=20)) is None


def test_a_spread_over_the_budget_net_was_ranked_ahead_of_one_that_fits():
    """The net debit is a hard constraint applied before ranking, not after.

    The long leg of the budget-matched spread may cost more than the budget on its own
    (the short leg pays for part of it); what may not exceed the budget is the spread.
    """
    c = _cases()[MON]

    def matched(budget, config=CFG):
        return ca.budget_matched_spread(c.chain, right="P", asof=c.day, budget=budget,
                                        config=config)

    long, short = matched(191.0)
    assert (long.occ_symbol, short.occ_symbol) == ("TSLA260930P00357500", "TSLA260930P00350000")
    assert (long.ask - short.bid) * 100 == pytest.approx(184.0)
    assert long.ask * 100 > 191.0                       # the long leg alone would not fit
    assert short.strike < long.strike and short.expiry == long.expiry
    # a smaller budget walks down the drive's own ranking to one that fits
    assert matched(150.0)[0].occ_symbol == "TSLA260930P00355000"
    assert matched(100.0)[0].occ_symbol == "TSLA260930P00352500"
    for budget in (60.0, 100.0, 150.0, 191.0, 250.0, 400.0):
        got = matched(budget)
        if got is not None:
            assert (got[0].ask - got[1].bid) * 100 <= min(budget, 250.0) + 1e-9, budget
    # the budget the drive itself would apply is the tighter of its own cap and the one given
    small = dict(CFG, capital=500.0)                      # R2's cap on a float of $500: $125
    assert ca.effective_budget(small, 191.0) == pytest.approx(125.0)
    got = matched(191.0, small)
    assert (got[0].ask - got[1].bid) * 100 <= 125.0 + 1e-9
    assert ca.pick_at_budget(c.chain, right="P", asof=c.day, budget=191.0,
                             config=small).ask * 100 <= 125.0


# ----------------------------------------- 6 overlapping entries are not independent
LEDGER_TRIPS = [   # the 11 real round trips of 28-29 Sep: entry fill, exit fill (UTC)
    ("2026-09-28T13:47:06.578", "2026-09-28T15:47:25.074"),
    ("2026-09-28T14:21:09.047", "2026-09-28T15:48:21.197"),
    ("2026-09-28T14:53:12.758", "2026-09-28T16:53:35.852"),
    ("2026-09-28T16:23:31.154", "2026-09-28T18:12:43.965"),
    ("2026-09-28T17:48:43.600", "2026-09-28T19:41:00.865"),
    ("2026-09-28T19:05:55.565", "2026-09-28T19:42:00.116"),
    ("2026-09-29T13:47:03.389", "2026-09-29T15:48:25.454"),
    ("2026-09-29T14:17:06.559", "2026-09-29T16:17:31.632"),
    ("2026-09-29T15:25:20.666", "2026-09-29T16:18:31.994"),
    ("2026-09-29T18:44:03.665", "2026-09-29T19:40:13.193"),
    ("2026-09-29T19:21:08.630", "2026-09-29T19:41:11.956"),
]


def _trip_windows() -> list[ca.HoldWindow]:
    return [ca.HoldWindow(dt.datetime.fromisoformat(a + "+00:00"),
                          dt.datetime.fromisoformat(b + "+00:00"), key=str(i + 1))
            for i, (a, b) in enumerate(LEDGER_TRIPS)]


def test_overlapping_entries_were_counted_as_independent_observations():
    kept = ca.independent_windows(_trip_windows())
    assert len(kept) == 5                                       # 11 entries, 5 windows
    assert [w.key for w in kept] == ["1", "4", "6", "7", "10"]
    # the report carries the same count, never the raw 11
    recs = [_hold_rec(dt.date.fromisoformat(a[:10]), dt.datetime.fromisoformat(a + "+00:00"),
                      cut=False, pnl=1.0, carry=-1.0) for a, _ in LEDGER_TRIPS]
    for r, (_, b) in zip(recs, LEDGER_TRIPS, strict=True):
        r["exits"]["real"]["at"] = dt.datetime.fromisoformat(b + "+00:00").isoformat()
    real = ca.summarise(recs)["structures"]["single_191"]["real_exit"]
    assert real["n"] == 11 and real["independent_n"] == 5
    # and the same sweep runs over every hold: 11 full 120-minute holds that overlap in
    # time are 5 observations, not 11 (here each hold ends where the real trip did)
    for r, (_, b) in zip(recs, LEDGER_TRIPS, strict=True):
        r["exits"]["120"]["at"] = dt.datetime.fromisoformat(b + "+00:00").isoformat()
    hold = ca.summarise(recs)["structures"]["single_191"]["holds"]["120"]
    assert hold["n_full_hold"] == 11 and hold["independent_n"] == 5


# ------------------------------------------------ 7 the direction term in the carry
def test_the_direction_term_was_left_inside_the_carry():
    c = _cases()[MON]
    for name in ("single_191", "spread_on_191pick", "spread_budget_matched"):
        legs = _structures(MON)[name]
        p = _price(MON, name)
        # the independent expectation, from the raw rows: pnl - sign * delta * dS * 100
        long, short = legs[0][0], (legs[1][0] if len(legs) > 1 else None)
        delta = long.abs_delta - (short.abs_delta if short else 0.0)
        exit_row = c.series[long.occ_symbol].at(REAL_EXIT[MON])
        d_spot = exit_row.underlying_last - long.underlying_last
        want = p.pnl_usd - (-1.0) * delta * d_spot * 100.0           # a put: sign is -1
        got = ca.carry_decomposition(p, "P")
        assert got["carry"] == pytest.approx(want, abs=0.005)
        assert ca.direction_removed_carry(pnl_usd=p.pnl_usd, right="P", net_delta=delta,
                                          spot_in=long.underlying_last,
                                          spot_out=exit_row.underlying_last) == pytest.approx(want)
        assert got["carry"] != pytest.approx(p.pnl_usd, abs=1.0)      # the direction is large here
        # the parts add up to the whole
        assert got["direction"] + got["carry"] == pytest.approx(got["pnl"])
        assert got["carry"] == pytest.approx(got["bid_ask"] + got["fees"] + got["time_and_vol"])
    # the spread's bet is the NET delta, not the long leg's
    sp = _price(MON, "spread_on_191pick")
    assert sp.net_delta == pytest.approx(0.1149)
    # a call gains when the underlying rises: the sign flips with the right
    assert ca.direction_term_usd("C", 0.2, 100.0, 101.0) == pytest.approx(20.0)
    assert ca.direction_term_usd("P", 0.2, 100.0, 101.0) == pytest.approx(-20.0)
    with pytest.raises(ValueError):
        ca.direction_term_usd("X", 0.2, 100.0, 101.0)


# ------------------------------------------------ 8 a level from a second source
def _levels(sources: dict[dt.date, str], value: float = 0.40) -> dict:
    return {(d, s): value for d, s in sources.items()}


MON5 = dt.date(2026, 10, 5)
PRIOR = [dt.date(2026, 9, 28), dt.date(2026, 9, 29), dt.date(2026, 9, 30),
         dt.date(2026, 10, 1), dt.date(2026, 10, 2)]


def test_a_five_day_iv_level_was_built_from_a_second_source():
    ok = ca.iv_ratio(0.44, MON5, _levels(dict.fromkeys(PRIOR, "webull_chain")))
    assert ok.status == "ok" and ok.ratio == pytest.approx(1.1) and ok.sessions_found == 5
    # three of the five from Cboe: the level is refused, not a mix
    daily = {(d, "cboe_delayed"): 0.42 for d in PRIOR[:3]} | _levels(
        dict.fromkeys(PRIOR[3:], "webull_chain"))
    r = ca.iv_ratio(0.44, MON5, daily)
    assert r.status == "insufficient" and r.ratio is None and r.level is None
    assert r.sessions_found == 2 and "another source" in r.reason
    # four Webull sessions of five
    four = ca.iv_ratio(0.44, MON5, _levels(dict.fromkeys(PRIOR[1:], "webull_chain")))
    assert four.status == "insufficient" and four.ratio is None
    # they must be the five immediately preceding sessions: an older one does not stand in
    skipped = _levels(dict.fromkeys(PRIOR[:2] + PRIOR[3:], "webull_chain")) | {
        (dt.date(2026, 9, 25), "webull_chain"): 0.4}
    assert ca.iv_ratio(0.44, MON5, skipped).status == "insufficient"
    # a weekend and the entry's own session are not "previous sessions"
    assert ca.iv_ratio(0.44, dt.date(2026, 9, 30), _levels(
        dict.fromkeys(PRIOR[:2], "webull_chain"))).status == "insufficient"
    # the entry's own IV unknown is its own status, not a ratio
    assert ca.iv_ratio(None, MON5, _levels(dict.fromkeys(PRIOR, "webull_chain"))
                       ).status == "entry_iv_unknown"

    # the daily level keeps the source in its key and needs a session's worth of readings
    base = dt.datetime(2026, 9, 29, 14, 0, tzinfo=UTC)
    pts = [(base + dt.timedelta(minutes=i), "webull_chain", 0.4) for i in range(200)]
    pts += [(base + dt.timedelta(minutes=i), "cboe_delayed", 0.5) for i in range(200)]
    pts += [(base + dt.timedelta(days=1, minutes=i), "webull_chain", 0.4) for i in range(5)]
    daily = ca.daily_atm_iv(pts)
    assert daily[(dt.date(2026, 9, 29), "webull_chain")] == pytest.approx(0.4)
    assert daily[(dt.date(2026, 9, 29), "cboe_delayed")] == pytest.approx(0.5)
    assert (dt.date(2026, 9, 30), "webull_chain") not in daily      # 5 readings is not a session
    # the entry's own reading is the latest of the same source within 130 s
    entry = base + dt.timedelta(minutes=10, seconds=30)
    assert ca.entry_atm_iv(pts, entry) == pytest.approx(0.4)
    assert ca.entry_atm_iv(pts, entry, source="nasdaq_chain") is None
    assert ca.entry_atm_iv(pts, base + dt.timedelta(hours=9)) is None


def _iv_ledger(path: Path, rows: list[tuple[str, str, float]]) -> Path:
    con = sqlite3.connect(path)
    con.execute("create table chain_summary (snapshot_ts text, source text, atm_iv real)")
    con.executemany("insert into chain_summary values (?, ?, ?)", rows)
    con.commit()
    con.close()
    return path


def _session_readings(day: dt.date, source: str, *, naive: bool = False, n: int = 200,
                      value: float = 0.40) -> list[tuple[str, str, float]]:
    start = dt.datetime.combine(day, dt.time(9, 35), tzinfo=ET)
    out = []
    for i in range(n):
        t = (start + dt.timedelta(minutes=i)).astimezone(UTC)
        out.append(((t.replace(tzinfo=None) if naive else t).isoformat(), source, value))
    return out


def test_a_five_day_iv_level_was_built_from_a_second_source_at_the_script(tmp_path):
    """The script labels each recorded reading with ITS source and refuses a naive stamp;
    the module's rule is only as good as what the script hands it."""
    web = ["webull_chain"] * 2
    rows = []
    for day, src in zip(PRIOR, [*web, "cboe_delayed", "cboe_delayed", "cboe_delayed"],
                        strict=True):
        rows += _session_readings(day, src)
    ledger = _iv_ledger(tmp_path / "a.sqlite3", rows)
    points = car.read_atm_iv_points(ledger)
    assert {src for _, src, _ in points} == {"webull_chain", "cboe_delayed"}
    assert all(t.tzinfo is not None for t, _, _ in points)
    assert sum(1 for _, src, _ in points if src == "webull_chain") == 400
    r = ca.iv_ratio(0.44, MON5, ca.daily_atm_iv(points))
    assert r.status == "insufficient" and r.ratio is None
    assert r.sessions_found == 2 and "another source" in r.reason

    # the very same five sessions, every one webull, are a level
    rows = [x for day in PRIOR for x in _session_readings(day, "webull_chain")]
    ok = ca.iv_ratio(0.44, MON5, ca.daily_atm_iv(
        car.read_atm_iv_points(_iv_ledger(tmp_path / "b.sqlite3", rows))))
    assert ok.status == "ok" and ok.sessions_found == 5 and ok.ratio == pytest.approx(1.1)

    # a session whose stamps carry no zone is not guessed to be UTC: it is not a session
    rows = [x for day in PRIOR if day != PRIOR[3] for x in _session_readings(day, "webull_chain")]
    rows += _session_readings(PRIOR[3], "webull_chain", naive=True)
    points = car.read_atm_iv_points(_iv_ledger(tmp_path / "c.sqlite3", rows))
    assert len(points) == 800                                  # the 200 naive readings are gone
    r = ca.iv_ratio(0.44, MON5, ca.daily_atm_iv(points))
    assert r.status == "insufficient" and r.sessions_found == 4

    # unparseable text is skipped, a missing table or file is an empty answer, not a crash
    junk = _iv_ledger(tmp_path / "d.sqlite3", [("not a time", "webull_chain", 0.4)])
    assert car.read_atm_iv_points(junk) == []
    assert car.read_atm_iv_points(tmp_path / "missing.sqlite3") == []


# -------------------------- 9 a modelled number must not be quoted as a recorded one
def test_a_modelled_price_was_quoted_as_a_recorded_one():
    c = _cases()[MON]
    entry = ca.DriveEntry(market_date=c.day, fill_at=c.fill, exit_at=REAL_EXIT[MON],
                          exit_reason="time", occ_symbol="TSLA261002P00335000", right="P")
    iv = ca.iv_ratio(0.43, c.day, {})
    recs = ca.entry_records(entry, c.chain, c.series, config=CFG, iv=iv)
    assert [r["structure"] for r in recs] == list(ca.STRUCTURES)
    for r in recs:
        assert (r["venue"], r["source"], r["price_basis"]) == ("webull", "webull_chain", "recorded")
        assert r["atm_iv"]["status"] == "insufficient" and r["atm_iv"]["ratio"] is None
        assert r["rich_expiry_skip_replicated"] is False
    by = {r["structure"]: r for r in recs}
    assert by["spread_on_191pick"]["execution"] == "natural, not measured"
    assert by["spread_budget_matched"]["execution"] == "natural, not measured"
    assert "natural" in by["single_191"]["execution"] and "not measured" not in by["single_191"]["execution"]
    assert by["single_191"]["exits"]["real"]["pnl_usd"] == pytest.approx(4.88, abs=0.005)
    # a derived figure says so; it is never filed beside the recorded ones unlabelled
    summary = ca.summarise(recs)
    assert (summary["venue"], summary["source"], summary["price_basis"]) == (
        "webull", "webull_chain", "recorded")
    assert all(h["carry"]["derived"] is True
               for h in summary["structures"]["single_191"]["holds"].values() if h["carry"])
    json.dumps(recs, allow_nan=False)                      # and the file is valid JSON

    # a row of another tier is rejected, not blended
    foreign = dict(c.rows[0], source="cboe_delayed")
    with pytest.raises(ca.ForeignSource):
        ca.leg_from_book(_book_quote(foreign), foreign)
    odd = dataclasses.replace(next(iter(c.chain.legs)), source="cboe_delayed")
    with pytest.raises(ca.ForeignSource):
        ca.chain_view([*c.chain.legs[:5], odd])
    with pytest.raises(ca.ForeignSource):
        ca.price_structure(((odd, 1),), c.series, t_entry=c.fill, t_exit=REAL_EXIT[MON])


# ---------------------------------------- 10 the recorder can place no order
def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    mods: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module)
            mods.update(f"{n.module}.{a.name}" for a in n.names)
    return mods


@pytest.mark.parametrize("path", [MODULE, SCRIPT], ids=["module", "script"])
def test_the_alternatives_recorder_can_place_no_order(path):
    forbidden = ("tbot.broker", "tbot.app", "tbot.engine", "webull", "TradeClient", "ib_insync",
                 "alpaca")
    bad = sorted(m for m in _imports(path) if any(f in m for f in forbidden))
    assert not bad, f"{path.name} imports a path that can place an order: {bad}"
    assert "TradeClient" not in path.read_text()
    tree = ast.parse(path.read_text())
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
              for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not called & {"submit", "place_order", "cancel", "cancel_order", "amend",
                         "preview_order", "replace_order"}


def test_the_script_opens_the_ledger_only_read_only(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger.sqlite3"
    con = sqlite3.connect(ledger)
    con.execute("create table chain_summary (snapshot_ts text, source text, atm_iv real)")
    con.commit()
    con.close()
    seen: list[str] = []
    real = sqlite3.connect

    def spy(target, *a, **kw):
        seen.append(str(target))
        return real(target, *a, **kw)

    monkeypatch.setattr(car.sqlite3, "connect", spy)
    car.read_atm_iv_points(ledger)
    assert seen and all("mode=ro" in s for s in seen), seen
    con = car._ro_connect(ledger)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("insert into chain_summary values ('x', 'y', 1.0)")
    con.close()
    # no other place in the script opens a database
    src = SCRIPT.read_text()
    assert src.count("sqlite3.connect(") == 1


def test_the_recorder_loaded_a_trading_adapter_at_runtime():
    """The static check cannot see a transitive import; a fresh interpreter can."""
    code = (
        "import importlib.util, sys\n"
        f"sys.path.insert(0, {str(ROOT / 'src')!r})\n"
        f"spec = importlib.util.spec_from_file_location('ca_probe', {str(SCRIPT)!r})\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "sys.modules['ca_probe'] = mod\n"
        "spec.loader.exec_module(mod)\n"
        "print('\\n'.join(sorted(sys.modules)))\n")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         check=True, timeout=180)
    loaded = set(run.stdout.split())
    assert "ca_probe" in loaded
    brokers = {m for m in loaded if m.startswith("tbot.broker")}
    assert brokers <= {"tbot.broker", "tbot.broker.base", "tbot.broker.fees"}, sorted(brokers)
    assert "tbot.app" not in loaded and "tbot.engine" not in loaded
    sdk = sorted(m for m in loaded if m.split(".")[0] in ("webull", "alpaca", "ib_insync"))
    assert not sdk, f"a brokerage SDK is loaded by the recorder: {sdk}"


def test_the_recorder_loaded_a_trading_adapter_while_it_ran(tmp_path):
    """The whole report, run in a fresh interpreter, with the trading adapters walled off.

    Importing the script is not the risky moment: ``summarise`` lazily loads the repository's
    overlap sweep, which pulls the engine's module in, and ``main`` reads the ledger. The
    brokerage SDKs, the Webull trade client and the app are refused at the import system
    here, and what ended up loaded after a complete run is checked, not assumed.
    """
    root = _write_book(tmp_path / "pq")
    ledger = _ledger(tmp_path / "ledger.sqlite3")
    out = tmp_path / "ca.json"
    code = f"""
import datetime as dt, importlib.abc, importlib.util, json, sys
sys.path.insert(0, {str(ROOT / 'src')!r})
BLOCKED = ("webull", "alpaca", "ib_insync", "ibapi", "tbot.app", "tbot.broker.webull",
           "tbot.broker.registry", "tbot.broker.simulator")


class Wall(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in BLOCKED or name in BLOCKED:
            raise ImportError("blocked by the test: " + name)
        return None


sys.meta_path.insert(0, Wall())
spec = importlib.util.spec_from_file_location("ca_probe", {str(SCRIPT)!r})
mod = importlib.util.module_from_spec(spec)
sys.modules["ca_probe"] = mod
spec.loader.exec_module(mod)
from tbot.storage.roundtrips import RoundTrip
fill = dt.datetime(2026, 9, 29, 13, 46, 30, tzinfo=dt.UTC)
trip = RoundTrip(occ_symbol="TSLA261002P00335000", quantity=1, entry_price=1.02,
                 exit_price=1.0, entry_fees=0.05, exit_fees=0.07, opened_at=fill,
                 closed_at=fill + dt.timedelta(minutes=100),
                 why_bought={{"strategy": "opening_drive"}}, why_sold={{"reason": "time"}},
                 entry_venue="webull", exit_venue="webull")
mod.load_ledger_round_trips = lambda p: ([trip], [])
rc = mod.main(["--parquet", {str(root)!r}, "--sqlite", {str(ledger)!r}, "--out", {str(out)!r}],
              now=dt.datetime(2026, 10, 1, 22, 0, tzinfo=dt.UTC))
print(json.dumps({{"rc": rc, "modules": sorted(sys.modules)}}))
"""
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         timeout=300)
    assert run.returncode == 0, run.stderr[-2000:]
    result = json.loads(run.stdout.strip().splitlines()[-1])
    assert result["rc"] == 0 and out.exists()
    assert json.loads(out.read_text())["summary"]["verdict"].startswith("REFUSED")
    loaded = set(result["modules"])
    sdk = sorted(m for m in loaded if m.split(".")[0] in ("webull", "alpaca", "ib_insync", "ibapi"))
    assert not sdk, f"a brokerage SDK was loaded while the report ran: {sdk}"
    assert {"tbot.app", "tbot.broker.webull", "tbot.broker.registry",
            "tbot.broker.simulator"}.isdisjoint(loaded)
    assert {m for m in loaded if m.startswith("tbot.broker")} <= {
        "tbot.broker", "tbot.broker.base", "tbot.broker.fees"}
    # the lazy sweep really ran in this process, so the run above covered it
    assert "tbot.learning.shadow" in loaded


# ------------------------------------------------ called by something, off the bot
def test_the_alternatives_recorder_is_actually_called_by_something(tmp_path, monkeypatch):
    """A component that is built, tested and never called is not a feature.

    The call path is traced by running ``main`` rather than assumed; the drive's rule and the
    repository's sweep are imported rather than defined here; and the docstring says who
    runs the script and that nothing schedules it.
    """
    mod_tree = ast.parse(MODULE.read_text())
    defined = {n.name for n in mod_tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    for name in ("select_contract", "passes_liquidity", "independent_rows", "lab_budget"):
        assert name not in defined, f"{name} is copied into the module, not imported"
    imported = {a.name for n in ast.walk(mod_tree) if isinstance(n, ast.ImportFrom)
                for a in n.names}
    assert {"select_contract", "passes_liquidity", "independent_rows"} <= imported
    tree = ast.parse(SCRIPT.read_text())

    # The call path is TRACED, not read off the source: every function below is wrapped,
    # `main()` is run end to end on a synthetic recorded book, and a name that was never
    # actually entered fails. A name-based walk of the syntax tree is satisfied by any
    # attribute call of the same name; a run is not.
    entered: set[str] = set()

    def spy(owner, name):
        original = getattr(owner, name)

        @functools.wraps(original)
        def wrapper(*a, **k):
            entered.add(name)
            return original(*a, **k)

        monkeypatch.setattr(owner, name, wrapper)

    root = _write_book(tmp_path / "pq")
    ledger = _ledger(tmp_path / "ledger.sqlite3")
    monkeypatch.setattr(car, "load_ledger_round_trips", lambda p: ([_trip()], []))
    import tbot.learning.shadow as shadow
    script_names = ("in_session", "rule_config", "read_drive_entries", "read_atm_iv_points",
                    "load_day", "day_has_source", "merge_records", "read_existing",
                    "write_atomically", "render_report", "iter_book_snapshots",
                    "load_option_book", "load_ledger_round_trips")
    module_names = ("entry_records", "build_structures", "summarise", "iv_ratio",
                    "daily_atm_iv", "entry_atm_iv", "chain_view", "leg_from_book",
                    "adapter_mismatches", "to_option_quote", "option_quote",
                    "pick_at_budget", "half_delta_short", "budget_matched_spread",
                    "price_structure", "hold_exit", "carry_decomposition",
                    "independent_windows", "select_contract", "passes_liquidity")
    for name in script_names:
        spy(car, name)
    for name in module_names:
        spy(ca, name)
    spy(shadow, "independent_rows")
    out = tmp_path / "ca.json"
    code = car.main(["--parquet", str(root), "--sqlite", str(ledger), "--out", str(out)],
                    now=dt.datetime(2026, 10, 1, 22, 0, tzinfo=UTC))
    assert code == 0 and out.exists()
    missing = (set(script_names) | set(module_names) | {"independent_rows"}) - entered
    assert not missing, f"main() ran to completion and never entered: {sorted(missing)}"

    doc = ast.get_docstring(tree) or ""
    flat = " ".join(doc.split())
    assert "Who runs it" in flat and "Nothing schedules it" in flat
    assert "no durable scheduler" in flat and "refuses to run in session" in flat


RUNNER = ROOT / "scripts" / "nightly_learning.py"
_LOADERS = {"import_module", "__import__", "spec_from_file_location", "run_path", "run_module"}


def _loads_the_recorder(path: Path) -> bool:
    """True if the file IMPORTS or loads the recorder module or its script, by any route.

    Naming it is not importing it: the nightly runner has to name the script to start
    it as a child process, and a text search made that a failure of the build.
    """
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            if any("cost_alternatives" in a.name for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if "cost_alternatives" in (node.module or "") or any(
                    "cost_alternatives" in a.name for a in node.names):
                return True
        elif isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
            if name in _LOADERS and any(
                    isinstance(a, ast.Constant) and isinstance(a.value, str)
                    and "cost_alternatives" in a.value for a in ast.walk(node)):
                return True
    return False


def test_the_guard_on_the_recorder_failed_the_build_for_naming_it(tmp_path):
    """The nightly runner names the script to run it as a subprocess; that is not an import.

    It also must still catch an import, a from-import and a dynamic load by that runner.
    """
    runner = RUNNER.read_text()
    assert "cost_alternatives" in runner and not _loads_the_recorder(RUNNER)
    for body in ("import cost_alternatives_report",
                 "from tbot.research import cost_alternatives",
                 "from tbot.research.cost_alternatives import Pair",
                 "import importlib\nimportlib.import_module('tbot.research.cost_alternatives')",
                 "import importlib.util as u\n"
                 "u.spec_from_file_location('x', 'scripts/cost_alternatives_report.py')"):
        probe = tmp_path / "probe.py"
        probe.write_text(body + "\n")
        assert _loads_the_recorder(probe), body


def test_nothing_in_the_bot_imports_the_cost_alternatives_recorder():
    """Switched off by having no caller: the bot cannot behave differently because of it.

    Nothing under ``src`` may even name it. Of the scripts, only its own and the nightly
    runner's (which starts it as a child process and never imports it) may.
    """
    users = []
    # UI-2b built the reader this file's docstring said was a later group's: the
    # dashboard's read-only panel. It is the ONLY importer allowed, and it imports
    # the module lazily, inside the function that serves the panel, so importing the
    # dashboard imports nothing from here; it constructs no order path, because
    # this module imports no broker or engine (pinned by the test above).
    readers = {ROOT / "src" / "tbot" / "web" / "api.py"}
    # Segregation H's URL table names the panel's route, "/api/cost_alternatives", and
    # nothing else. It may not import the module at all, at the top or lazily.
    route_table = ROOT / "src" / "tbot" / "web" / "api_namespace.py"
    # The entry-arms shadow (DRIVE-WAIT) is a second read-only research tool and reuses this
    # module's chain view and pricing instead of copying them, which is the point of naming
    # it. It is off the trading path by its own test (nothing under src imports it).
    # The FLIP-A reversal shadow is a third such tool; it prices through this module's chain view
    # and pricing, and tests/test_flip_shadow.py pins that nothing under src imports it.
    # STRATEGY-SPACE's own offline backtest (3 Nov 2026) is a fourth: it reuses this module's
    # leg/chain/quote construction (``leg_from_book``, ``chain_view``, ``option_quote``) instead of
    # duplicating it, reads every store read-only, places no order, and nothing under src imports it
    # either (only scripts/strategy_space_backtest.py does, a read-only CLI).
    peers = {ROOT / "src" / "tbot" / "shadow_learning" / "research" / "entry_arms.py",
             ROOT / "scripts" / "replay_entry_arms.py",
             ROOT / "src" / "tbot" / "shadow_learning" / "research" / "flip_shadow.py",
             ROOT / "scripts" / "replay_flip_shadow.py",
             ROOT / "src" / "tbot" / "shadow_learning" / "strategy_space" / "backtest.py"}
    for path in (ROOT / "src" / "tbot").rglob("*.py"):
        if path == MODULE or path in peers:
            continue
        if path == route_table:
            text = path.read_text()
            assert not [ln for ln in text.splitlines() if "cost_alternatives" in ln
                        and ln.strip().startswith(("import ", "from "))], \
                "the URL table imports the recorder"
            assert text.count("cost_alternatives") == text.count('"/api/cost_alternatives"'), \
                "the URL table names the recorder beyond its route"
            continue
        if path in readers:
            top_level = [ln for ln in path.read_text().splitlines()
                         if ln.startswith(("import ", "from ")) and "cost_alternatives" in ln]
            assert not top_level, f"the dashboard imports the recorder at import time: {top_level}"
            continue
        if "cost_alternatives" in path.read_text():
            users.append(str(path.relative_to(ROOT)))
    for path in (ROOT / "scripts").glob("*.py"):
        if path == SCRIPT or path in peers:
            continue
        if path == RUNNER:
            if _loads_the_recorder(path):
                users.append(str(path.relative_to(ROOT)))
        elif "cost_alternatives" in path.read_text():
            users.append(str(path.relative_to(ROOT)))
    assert not users, f"something imports the shadow recorder: {users}"
    # the module has no import-time effect: importing it creates no file and no thread
    code = (f"import sys, threading; sys.path.insert(0, {str(ROOT / 'src')!r}); "
            "n = threading.active_count(); import tbot.research.cost_alternatives; "
            "assert threading.active_count() == n")
    subprocess.run([sys.executable, "-c", code], check=True, timeout=180)


# --------------------------------------------------- never in session, atomic, idempotent
def test_the_report_ran_in_session(tmp_path, monkeypatch):
    def et(day, hh, mm):
        return dt.datetime(2026, 10, day, hh, mm, tzinfo=ET).astimezone(UTC)

    assert car.in_session(et(1, 9, 30)) and car.in_session(et(1, 12, 0))
    assert car.in_session(et(1, 16, 4)) and not car.in_session(et(1, 16, 5))
    assert not car.in_session(et(1, 9, 29)) and not car.in_session(et(1, 21, 30))
    assert not car.in_session(et(3, 11, 0))                    # a Saturday
    with pytest.raises(ValueError):
        car.in_session(dt.datetime(2026, 10, 1, 12, 0))

    opened: list[str] = []
    monkeypatch.setattr(car, "read_drive_entries", lambda *a, **k: opened.append("ledger"))
    out = tmp_path / "ca.json"
    code = car.main(["--out", str(out), "--sqlite", str(tmp_path / "x"),
                     "--parquet", str(tmp_path)], now=et(1, 11, 0))
    assert code == car.IN_SESSION_EXIT == 3
    assert not opened and not out.exists()
    # after the close the guard lets it through (and finds nothing to record here)
    monkeypatch.setattr(car, "read_drive_entries", lambda *a, **k: ([], []))
    assert car.main(["--out", str(out), "--sqlite", str(tmp_path / "x"),
                     "--parquet", str(tmp_path)], now=et(1, 16, 6)) == car.NOTHING_TO_RECORD_EXIT


def test_a_half_written_report_replaced_the_good_one(tmp_path, monkeypatch):
    real_replace = os.replace
    out = tmp_path / "ca.json"
    car.write_atomically(out, {"schema": 1, "records": [{"key": "a"}]})
    good = out.read_text()
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(car.os, "replace", boom)
    with pytest.raises(OSError):
        car.write_atomically(out, {"schema": 1, "records": [{"key": "b"}]})
    monkeypatch.setattr(car.os, "replace", real_replace)
    assert out.read_text() == good                            # the old file is untouched
    assert [p.name for p in tmp_path.iterdir()] == ["ca.json"]   # and no temp file is left
    with pytest.raises(ValueError):                           # NaN is not JSON
        car.write_atomically(out, {"x": float("nan")})
    assert out.read_text() == good
    # merging replaces by key and never duplicates
    old = [{"key": "a", "v": 1}, {"key": "b", "v": 1}]
    merged = car.merge_records(old, [{"key": "b", "v": 2}, {"key": "c", "v": 2}])
    assert [(r["key"], r["v"]) for r in merged] == [("a", 1), ("b", 2), ("c", 2)]
    assert car.merge_records(merged, merged) == merged


# ------------------------------------------- end to end on a synthetic recorded book
DAY = dt.date(2026, 9, 29)
EXPIRY = dt.date(2026, 10, 2)
# strike, |delta|, bid, ask: P1 is the best delta but over the $191 budget
PUTS = {"TSLA261002P00340000": (-0.30, 2.00, 2.04),
        "TSLA261002P00335000": (-0.20, 1.00, 1.02),
        "TSLA261002P00330000": (-0.09, 0.50, 0.52)}


def _at(hh: int, mm: int, ss: int = 0) -> dt.datetime:
    return dt.datetime.combine(DAY, dt.time(hh, mm, ss), tzinfo=ET).astimezone(UTC)


def _prow(ingest: dt.datetime, occ: str, *, source: str = "webull_chain", age: float = 5.0,
          bid: float | None = None, ask: float | None = None, und: float = 340.0) -> dict:
    delta, b, a = PUTS[occ]
    taken = ingest - dt.timedelta(seconds=4)
    bid = b if bid is None else bid
    ask = a if ask is None else ask
    return {
        "snapshot_key": f"{source}@{taken.isoformat()}", "occ_symbol": occ, "root": "TSLA",
        "right": "P", "strike": float(occ[-8:]) / 1000.0, "expiry": EXPIRY,
        "dte": (EXPIRY - DAY).days, "bid": bid, "ask": ask, "bid_size": 10.0, "ask_size": 10.0,
        "mid": (bid + ask) / 2.0, "last": None, "last_trade_at": None, "volume": 100.0,
        "volume_known": True, "open_interest": 500.0, "open_interest_known": True,
        "iv": 0.45, "iv_known": True, "delta": delta, "gamma": 0.01, "theta": -0.20,
        "vega": 0.10, "vega_known": True, "snapshot_ts": taken, "ingest_ts": ingest,
        "market_date": DAY, "source": source, "spot": und, "underlying_last": und,
        "underlying_realtime": True, "data_age_s": 4.0, "age_is_measured": True,
        "assumed_delay_s": None, "publisher_stamped": True, "greeks_source": "vendor",
        "greeks_solved_at": None, "solved_rate": None, "solved_rate_source": None,
        "quoted_at": None, "quote_age_s": age, "field_sources": None, "recorded_at": ingest,
        "fetched_at": None, "carried": None,
        "session_phase": None, "book_scope": None,
        "delta_known": None, "gamma_known": None, "theta_known": None,
    }


def _write_book(root: Path, *, extra_rows: list[dict] | None = None) -> Path:
    rows = []
    t = _at(9, 30, 5)
    while t <= _at(12, 30, 5):
        # the underlying slides a little so the direction term is not zero
        und = 340.0 - 0.01 * (t - _at(9, 30)).total_seconds() / 60.0
        rows += [_prow(t, occ, und=und) for occ in PUTS]
        t += dt.timedelta(minutes=1)
    rows += extra_rows or []
    directory = root / DIR_NAME / f"date={DAY.isoformat()}"
    directory.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(
        [{f.name: r[f.name] for f in SCHEMA} for r in rows], schema=SCHEMA),
        directory / "book-0001-test.parquet")
    return root


def _ledger(path: Path) -> Path:
    con = sqlite3.connect(path)
    con.execute("create table chain_summary (snapshot_ts text, source text, atm_iv real)")
    con.execute("insert into chain_summary values (?, 'webull_chain', 0.43)",
                (_at(9, 46, 5).isoformat(),))
    con.commit()
    con.close()
    return path


_SAME = object()


def _trip(venue: str | None = "webull", fill: dt.datetime | None = None,
          strategy: str = "opening_drive", exit_venue: object = _SAME) -> RoundTrip:
    fill = fill or _at(9, 46, 30)
    return RoundTrip(occ_symbol="TSLA261002P00335000", quantity=1, entry_price=1.02,
                     exit_price=1.0, entry_fees=0.05, exit_fees=0.07, opened_at=fill,
                     closed_at=fill + dt.timedelta(minutes=100),
                     why_bought={"strategy": strategy}, why_sold={"reason": "time"},
                     entry_venue=venue, exit_venue=venue if exit_venue is _SAME else exit_venue)


def _run(tmp_path, monkeypatch, trips, *, book_extra=None, name="ca.json"):
    root = _write_book(tmp_path / "pq", extra_rows=book_extra)
    ledger = _ledger(tmp_path / "ledger.sqlite3")
    monkeypatch.setattr(car, "load_ledger_round_trips", lambda p: (list(trips), []))
    # The brief's recorded picks were struck at the old cost gate (see CFG above).
    monkeypatch.setattr(car, "rule_config", lambda: dict(CFG))
    out = tmp_path / name
    code = car.main(["--parquet", str(root), "--sqlite", str(ledger), "--out", str(out)],
                    now=dt.datetime(2026, 10, 1, 22, 0, tzinfo=UTC))
    return code, out


def test_the_report_end_to_end_is_idempotent_and_webull_only(tmp_path, monkeypatch, capsys):
    # a Cboe snapshot at the very same minute, with a better-looking put, must not be used
    foreign = [_prow(_at(9, 46, 20), "TSLA261002P00335000", source="cboe_delayed",
                     bid=0.10, ask=0.11)]
    code, out = _run(tmp_path, monkeypatch, [_trip()], book_extra=foreign)
    assert code == 0
    first = json.loads(out.read_text())
    recs = first["records"]
    assert [r["structure"] for r in recs] == sorted(ca.STRUCTURES)
    by = {r["structure"]: r for r in recs}
    assert all(r["status"] == "built" for r in recs)
    assert [leg["occ_symbol"] for leg in by["single_191"]["legs"]] == ["TSLA261002P00335000"]
    assert [leg["occ_symbol"] for leg in by["spread_on_191pick"]["legs"]] == [
        "TSLA261002P00335000", "TSLA261002P00330000"]
    assert [leg["occ_symbol"] for leg in by["spread_budget_matched"]["legs"]] == [
        "TSLA261002P00340000", "TSLA261002P00335000"]
    assert by["single_191"]["legs"][0]["ask"] == 1.02          # the Webull ask, not Cboe's 0.11
    # bought at the 1.02 ask at 09:46:30, sold at the 1.00 bid at 11:26 (the book is flat in price)
    real = by["single_191"]["exits"]["real"]
    assert real["priced"] and real["fresh"]
    assert real["pnl_usd"] == pytest.approx((1.00 - 1.02) * 100 - 0.12)
    assert by["single_191"]["exits"]["30"]["pnl_usd"] == pytest.approx(-2.12)
    assert first["summary"]["verdict"].startswith("REFUSED TO CONCLUDE")
    assert first["summary"]["gates_applied"] is False
    assert by["single_191"]["atm_iv"]["status"] == "insufficient"
    assert first["notes"] and any("ignored, not merged" in n for n in first["notes"])
    printed = capsys.readouterr().out
    assert "independent_n" in printed and "Gates for moving on" in printed

    # a second run replaces by key: same records, same summary, no duplicate, no temp file
    code2 = car.main(["--parquet", str(tmp_path / "pq"), "--sqlite", str(tmp_path / "ledger.sqlite3"),
                      "--out", str(out)], now=dt.datetime(2026, 10, 1, 23, 0, tzinfo=UTC))
    second = json.loads(out.read_text())
    assert code2 == 0
    assert second["records"] == first["records"] and second["summary"] == first["summary"]
    assert len({r["key"] for r in second["records"]}) == len(second["records"]) == 3
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("ca.json")) == ["ca.json"]


def test_a_simulated_trip_was_recorded_as_a_real_drive_entry(tmp_path, monkeypatch, capsys):
    trips = [_trip(venue="simulator"), _trip(strategy="news", fill=_at(11, 0, 0))]
    code, out = _run(tmp_path, monkeypatch, trips)
    assert code == car.NOTHING_TO_RECORD_EXIT and not out.exists()
    assert "not real webull trips" in capsys.readouterr().out
    monkeypatch.setattr(car, "load_ledger_round_trips",
                        lambda p: ([_trip(venue="simulator"), _trip(venue="webull")], []))
    got, notes = car.read_drive_entries(tmp_path / "ledger.sqlite3")
    assert len(got) == 1 and got[0].occ_symbol == "TSLA261002P00335000"
    assert any("not real webull trips" in n for n in notes)


def test_a_trip_that_was_not_wholly_a_webull_trade_was_recorded_as_a_real_drive_entry(
        tmp_path, monkeypatch):
    """The venue clause and the tier clause each guard something the other cannot.

    * tier alone lets through a real trade at another venue (``ibkr`` both ways is the
      ``recorded`` tier), and this ledger is Webull's;
    * venue alone (the entry's) lets through a trip whose two halves disagree
      (bought at Webull, sold in the simulator), which is a mixed-tier artifact.
    """
    kept = _trip(venue="webull", fill=_at(9, 46, 30))
    cases = {
        "simulated both ways": _trip(venue="simulator", fill=_at(9, 50, 0)),
        "bought at webull, sold in the simulator (mixed)": _trip(
            venue="webull", exit_venue="simulator", fill=_at(10, 0, 0)),
        "bought in the simulator, sold at webull (mixed)": _trip(
            venue="simulator", exit_venue="webull", fill=_at(10, 10, 0)),
        "a real trade at another venue (recorded tier, not webull)": _trip(
            venue="ibkr", fill=_at(10, 20, 0)),
        "venue never recorded (unknown tier)": _trip(
            venue=None, exit_venue=None, fill=_at(10, 30, 0)),
        "sold at webull, entry venue unknown": _trip(
            venue=None, exit_venue="webull", fill=_at(10, 40, 0)),
    }
    monkeypatch.setattr(car, "load_ledger_round_trips",
                        lambda p: ([kept, *cases.values()], []))
    got, notes = car.read_drive_entries(tmp_path / "x")
    assert [e.fill_at for e in got] == [kept.opened_at], \
        "only the wholly-webull trip is a real drive entry"
    assert any(f"{len(cases)} drive round trip(s) were not real webull trips" in n for n in notes)
    for label, trip in cases.items():
        monkeypatch.setattr(car, "load_ledger_round_trips", lambda p, t=trip: ([t], []))
        assert car.read_drive_entries(tmp_path / "x")[0] == [], label


# ------------------------------------------------------ unknown is not zero
def _raw_rows_without(field: str) -> list[dict]:
    return [dict(r, **{field: None}) for r in _cases()[MON].rows]


def test_a_row_with_no_open_interest_was_assumed_liquid():
    rows = _raw_rows_without("open_interest")
    chain = ca.chain_view(_leg(r) for r in rows)
    assert ca.pick_at_budget(chain, right="P", asof=_cases()[MON].day, budget=191.0,
                             config=CFG) is None
    assert all(leg.open_interest is None for leg in chain.legs)


def test_a_row_with_no_theta_was_charged_at_the_assumed_decay_not_at_zero():
    rows = _raw_rows_without("theta")
    chain = ca.chain_view(_leg(r) for r in rows)
    assert ca.pick_at_budget(chain, right="P", asof=_cases()[MON].day, budget=191.0,
                             config=CFG) is None


def test_a_short_leg_with_no_published_bid_size_was_sold_into_an_unknown_book():
    c = _cases()[MON]
    long = c.chain.get("TSLA260930P00352500")
    legs = tuple(dataclasses.replace(leg, bid_size=None) if leg.expiry == long.expiry
                 and leg.right == "P" else leg for leg in c.chain.legs)
    blind = dataclasses.replace(c.chain, legs=legs)
    assert ca.half_delta_short(c.chain, long, config=CFG) is not None
    assert ca.half_delta_short(blind, long, config=CFG) is None
    # and a short leg must be strictly further out of the money than the long
    short = ca.half_delta_short(c.chain, long, config=CFG)
    assert short.strike < long.strike
    assert abs(short.abs_delta - 0.5 * long.abs_delta) < 0.02


def test_a_recorded_zero_bid_at_the_exit_was_dropped_as_if_it_were_missing():
    long_in = _mk("TSLA261002P00335000", 0.20, 0.25, at=T0)
    out = T0 + dt.timedelta(minutes=30)
    zero = _mk("TSLA261002P00335000", 0.0, 0.05, at=out - dt.timedelta(seconds=10))
    series = {long_in.occ_symbol: ca.LegSeries([zero])}
    p = ca.price_structure(((long_in, 1),), series, t_entry=T0 + dt.timedelta(seconds=5),
                           t_exit=out)
    assert p.priced and p.pnl_usd == pytest.approx(-0.25 * 100 - 0.12)     # a real total loss
    # but a quote with no bid at all (None) is missing, not zero
    none_bid = dataclasses.replace(zero, bid=None)
    p2 = ca.price_structure(((long_in, 1),), {long_in.occ_symbol: ca.LegSeries([none_bid])},
                            t_entry=T0 + dt.timedelta(seconds=5), t_exit=out)
    assert not p2.priced


def test_an_entry_was_priced_from_a_snapshot_the_bot_did_not_yet_hold():
    c = _cases()[MON]
    entry = ca.DriveEntry(market_date=c.day, fill_at=c.fill - dt.timedelta(seconds=30),
                          exit_at=REAL_EXIT[MON], exit_reason="time",
                          occ_symbol="TSLA261002P00335000", right="P")
    recs = ca.entry_records(entry, c.chain, c.series, config=CFG,
                            iv=ca.iv_ratio(None, c.day, {}))
    assert all(r["status"] == "no_structure" for r in recs)
    assert "not been received" in recs[0]["reason"]
    # the pricing guard says the same on its own
    legs = _structures(MON)["single_191"]
    p = ca.price_structure(legs, c.series, t_entry=c.fill - dt.timedelta(seconds=30),
                           t_exit=REAL_EXIT[MON])
    assert not p.priced and "not yet held" in p.reason
    # and a snapshot more than 130 s old at the fill is not the fill's quote
    stale = dataclasses.replace(entry, fill_at=c.fill + dt.timedelta(minutes=5))
    r2 = ca.entry_records(stale, c.chain, c.series, config=CFG, iv=ca.iv_ratio(None, c.day, {}))
    assert all(r["status"] == "no_structure" and "130 s old" in r["reason"] for r in r2)


# ------------------------------------------------- a bare total is not a finding
def _many(n_sessions: int, per_day: int = 3) -> list[dict]:
    recs = []
    day = dt.date(2026, 10, 5)
    made = 0
    while made < n_sessions:
        if day.weekday() < 5:
            for k in range(per_day):
                fill = dt.datetime(day.year, day.month, day.day, 14 + 2 * k, 0, tzinfo=UTC)
                r = _hold_rec(day, fill, cut=False, pnl=2.0, carry=-3.0)
                r["exits"]["real"]["at"] = (fill + dt.timedelta(minutes=60)).isoformat()
                recs.append(r)
            made += 1
        day += dt.timedelta(days=1)
    return recs


def test_a_total_was_published_without_its_independent_count():
    below = ca.summarise(_many(5))
    real = below["structures"]["single_191"]["real_exit"]
    assert real["n"] == 15 and real["independent_n"] == 15
    assert below["verdict"].startswith("REFUSED TO CONCLUDE")
    assert "independent_n" in real and "total_usd" in real
    assert below["gates_applied"] is False and len(below["gates"]) == 4
    # 30 windows over 10 sessions reaches the floor and still applies no gate
    floor = ca.summarise(_many(10, per_day=3))
    assert floor["independent_n"] == 30 and floor["sessions"] == 10
    assert floor["verdict"].startswith("FLOOR REACHED")
    assert floor["gates_applied"] is False
    # 30 windows over only 9 sessions is still refused
    nine = ca.summarise(_many(9, per_day=4))
    assert nine["independent_n"] == 36 and nine["verdict"].startswith("REFUSED")
    # per-session signs travel with the totals
    assert [s["sign"] for s in below["structures"]["single_191"]["real_exit"]["per_session"]] == \
        ["+"] * 5
    assert ca.GATE_WINDOWS == 30 and ca.GATE_SESSIONS == 10


def test_a_session_that_lost_money_was_signed_as_a_win():
    """A sign is the sign of that session's total: a loser is '-', a flat day '0', and a
    day with a big loss and a small win nets negative."""
    days = [(dt.date(2026, 10, 5), [4.0, 3.0]),        # +7  -> +
            (dt.date(2026, 10, 6), [-5.0]),            # -5  -> -
            (dt.date(2026, 10, 7), [2.0, -2.0]),       # 0   -> 0
            (dt.date(2026, 10, 8), [9.0, -12.0])]      # -3  -> -  (a win and a bigger loss)
    recs = []
    for day, pnls in days:
        for k, pnl in enumerate(pnls):
            fill = dt.datetime(day.year, day.month, day.day, 14 + 2 * k, 0, tzinfo=UTC)
            r = _hold_rec(day, fill, cut=False, pnl=pnl, carry=-3.0)
            r["exits"]["real"]["at"] = (fill + dt.timedelta(minutes=60)).isoformat()
            recs.append(r)
    real = ca.summarise(recs)["structures"]["single_191"]["real_exit"]
    assert [(s["market_date"], s["sign"], s["total_usd"], s["n"]) for s in real["per_session"]] == [
        ("2026-10-05", "+", 7.0, 2), ("2026-10-06", "-", -5.0, 1),
        ("2026-10-07", "0", 0.0, 2), ("2026-10-08", "-", -3.0, 2)]
    assert real["total_usd"] == pytest.approx(-1.0) and real["independent_n"] == 7
    hold = ca.summarise(recs)["structures"]["single_191"]["holds"]["120"]
    assert [s["sign"] for s in hold["per_session"]] == ["+", "-", "0", "-"]
    assert [s["sign"] for s in hold["carry"]["per_session"]] == ["-"] * 4     # carry is -3 a trade


def test_the_stale_quote_exclusion_is_counted_not_hidden():
    recs = _many(1)
    recs[0]["exits"]["real"]["fresh"] = False
    block = ca.summarise(recs)["structures"]["single_191"]
    assert block["real_exit"]["n"] == 2
    assert block["excluded"]["stale_quote"] == 1 and block["excluded"]["unpriced_or_stale"] == 1


def test_a_naive_timestamp_was_guessed_to_be_utc():
    naive = dt.datetime(2026, 9, 29, 14, 0)
    leg = _mk("TSLA261002P00335000", 1.0, 1.1, at=T0)
    with pytest.raises(ValueError):
        ca.price_structure(((leg, 1),), {}, t_entry=naive, t_exit=T0)
    with pytest.raises(ValueError):
        ca.LegSeries([leg]).at(naive)
    with pytest.raises(ValueError):
        ca.leg_from_book(dataclasses.replace(_book_quote(_cases()[MON].rows[0]), taken_at=naive),
                         _cases()[MON].rows[0])
    assert math.isfinite(ca.CONTROL_BUDGET_USD)
