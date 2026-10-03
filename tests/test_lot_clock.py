"""The lot census (LOT-CLOCK A1): one record per lot, aged on the lot's own clock.

A position keeps the FIRST purchase's clock (``Portfolio.apply_fill`` sets ``opened_at``
only when the quantity goes up from zero), so a second lot of a contract already held
is sold on the first lot's two hours. ``risk/lot_clock.py`` counts those lots and
says which sales the position's clock cut short. It changes nothing the bot buys,
sells or sizes; nothing under ``src/`` imports it except through the operator script.

Below 30 independent observations anything built on these records is a design
decision, not a finding (CLAUDE.md section 5).

Every test is named after the mistake it guards. The golden test at the bottom runs
the 93 real ledger fills of 15 Sep to 1 Oct 2026 (frozen in the fixture) through both
this census and the bot's own ``Portfolio.apply_fill``.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tbot.risk import lot_clock as lc
from tbot.risk.lot_clock import ExitDecision, FillRow, build_lot_census

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "risk" / "lot_clock.py"
FIXTURE = ROOT / "tests" / "fixtures" / "lot_clock_webull_paths.json"
ET = ZoneInfo("America/New_York")
OCC = "TSLA261002P00335000"
OCC2 = "TSLA260930P00350000"


def et(day: int, hour: int, minute: int, second: int = 0, *, month: int = 9) -> dt.datetime:
    """An Eastern wall time in 2026. 28 Sep is a Monday."""
    return dt.datetime(2026, month, day, hour, minute, second, tzinfo=ET)


def buy(order: str, when: dt.datetime | None, price: float = 1.00, *, qty: int = 1,
        occ: str = OCC, venue: str | None = "webull", fees: float = 0.05) -> FillRow:
    return FillRow(order_id=order, occ_symbol=occ, quantity=qty, price=price, fees=fees,
                   filled_at=when, venue=venue)


def sell(order: str, when: dt.datetime | None, price: float = 1.00, *, qty: int = 1,
         occ: str = OCC, venue: str | None = "webull", fees: float = 0.07) -> FillRow:
    return FillRow(order_id=order, occ_symbol=occ, quantity=-abs(qty), price=price, fees=fees,
                   filled_at=when, venue=venue)


def decided(when: dt.datetime | None, reason: str | None) -> ExitDecision:
    return ExitDecision(decided_at=when, reason=reason)


def census_of(fills, decisions=None, *, hours: float = 2.0, **kw):
    return build_lot_census(fills, decisions or {}, max_hold_hours=hours, **kw)


# --------------------------------------------------------------------------- the lot's own clock
def two_lots_both_sold_by_time():
    """The 28 Sep shape: a second lot 34 minutes after the first, both sold by TIME one
    minute apart, the engine's reason on each being the position's 2.0 hours."""
    fills = [
        buy("b1", et(28, 9, 47)),
        buy("b2", et(28, 10, 21), 0.83),
        sell("s1", et(28, 11, 47, 38), 0.86),
        sell("s2", et(28, 11, 48, 38), 0.80),
    ]
    decisions = {"s1": decided(et(28, 11, 47, 30), "time"),
                 "s2": decided(et(28, 11, 48, 30), "time")}
    return fills, decisions


def test_the_lot_census_gave_a_second_lot_its_positions_clock():
    """Lot 2 was bought at 10:21 and sold by the TIME rule at 11:48:30: 87.5 minutes of its
    OWN life. Aged from the position's open (09:47) it is 121.5 minutes old and looks like
    a lot that served its two hours, which is exactly the mistake the census is for."""
    fills, decisions = two_lots_both_sold_by_time()
    first, second = census_of(fills, decisions).counted
    assert (first.lot_no, second.lot_no) == (1, 2)
    assert second.own_age_trading_min == pytest.approx(87.5)
    assert second.position_age_trading_min == pytest.approx(121.5)
    assert second.position_opened_at == et(28, 9, 47)
    assert second.clock_cut_short_minutes == pytest.approx(32.5)
    assert second.clock_was_cut_short
    # the first lot did serve its two hours (120.5 minutes): not cut short
    assert first.own_age_trading_min == pytest.approx(120.5)
    assert first.clock_cut_short_minutes == 0.0
    assert not first.clock_was_cut_short


def test_the_lot_census_paired_a_sell_with_the_newest_lot():
    """FIFO is the repository's convention (``/api/trades``, the post-mortem, the
    portfolio): one sell closes the OLDER lot, and the younger stays open."""
    fills = [buy("b1", et(28, 10, 0), 1.00), buy("b2", et(28, 10, 5), 2.00),
             sell("s1", et(28, 10, 30), 3.00)]
    first, second = census_of(fills, {"s1": decided(et(28, 10, 29), "target")}).counted
    assert first.price == 1.00 and first.sold_price == 3.00
    assert first.sold_at == et(28, 10, 30)
    assert second.price == 2.00 and second.sold_at is None and second.sold_price is None


def test_the_lot_census_charged_the_night_to_a_lots_clock():
    """Bought Monday 15:00, sold by a decision Tuesday 10:00: one hour to Monday's close plus
    half an hour from Tuesday's open is 90 trading minutes, not the 1,140 on a wall clock.
    Charging the night aged an overnight lot past every limit it had barely started."""
    fills = [buy("b1", et(28, 15, 0)), sell("s1", et(29, 10, 0, 8), 0.9)]
    (lot,) = census_of(fills, {"s1": decided(et(29, 10, 0), "time")}).counted
    assert lot.own_age_trading_min == pytest.approx(90.0)
    assert lot.clock_cut_short_minutes == pytest.approx(30.0)
    assert (lot.decided_at - lot.bought_at).total_seconds() / 60 > 1000   # the wall clock is huge


def test_the_lot_census_invented_a_fill_time_for_a_lot_without_one():
    """A lot whose fill time is not known has no clock. It is skipped and listed; it is never
    given the position's clock or now, and the position it opened has no known open time
    for the lot after it. Unknown is not a time."""
    fills = [buy("b1", None, 1.00), buy("b2", et(28, 10, 30), 1.10),
             sell("s1", et(28, 11, 0, 5), 1.0), sell("s2", et(28, 12, 30, 5), 1.2)]
    decisions = {"s1": decided(et(28, 11, 0), "stop"), "s2": decided(et(28, 12, 30), "time")}
    census = census_of(fills, decisions)
    assert [f.order_id for f in census.skipped] == ["b1"]
    (only,) = census.counted
    assert only.lot_no == 2                    # still the second purchase of the position
    assert only.bought_at == et(28, 10, 30)
    assert only.position_opened_at is None     # the first lot's time is unknown, not 10:30, not now
    assert only.position_age_trading_min is None
    assert only.own_age_trading_min == pytest.approx(120.0)
    assert only.clock_cut_short_minutes == 0.0     # sold at 120.0, not under it


def test_the_lot_census_counted_the_simulator_among_the_webull_lots():
    """The simulator was its own counterparty. A simulator, an unknown and an absent venue
    are returned in a separate bucket and never counted, and they do not take a Webull
    position's number either."""
    fills = [
        buy("sim1", et(28, 9, 40), venue="simulator"),
        buy("w1", et(28, 9, 50), venue="webull"),
        buy("u1", et(28, 9, 51), venue="unknown"),
        buy("n1", et(28, 9, 52), venue=None),
        buy("w2", et(28, 10, 20), venue="webull"),
    ]
    census = census_of(fills)
    assert [(r.venue, r.lot_no) for r in census.counted] == [("webull", 1), ("webull", 2)]
    assert sorted(str(r.venue) for r in census.excluded) == ["None", "simulator", "unknown"]
    summary = census.summary()
    assert (summary.lots, summary.positions, summary.add_ons) == (2, 1, 1)
    assert summary.excluded_other_venue == 3
    assert {r.position_no for r in census.counted} == {1}


def test_the_lot_census_disagreed_with_the_book_on_the_real_ledger():
    """The golden test: the 93 real fills of 14 Sep to 1 Oct (88 Webull fills; the 5 simulator fills
    are one excluded lot and three phantom closes, never counted) give 44 lots in 31
    positions, 13 add-ons and 4 lots the position's clock cut short, 52.9, 61.0, 32.9 and
    67.0 minutes; and every lot, its position's open time and its age order agree with what
    ``Portfolio.apply_fill`` held, fill by fill."""
    from tbot.risk.lot_clock import fills_from_rows
    from tbot.risk.portfolio import Portfolio

    doc = json.loads(FIXTURE.read_text())
    fills = fills_from_rows(doc["fills"])
    decisions = lc.decisions_from_rows(doc["decisions"])
    census = census_of(fills, decisions)
    s = census.summary()
    assert (s.lots, s.positions, s.add_ons) == (44, 31, 13)
    assert (s.second_lots, s.third_lots) == (11, 2)
    assert (s.multi_lot_positions, s.lots_in_multi_lot_positions) == (11, 24)
    assert s.clock_cut == 4
    assert s.excluded_other_venue == 1 and s.skipped_no_fill_time == 0 and s.unmatched_sells == 0
    cut = sorted(round(r.clock_cut_short_minutes, 1) for r in census.counted
                 if r.clock_was_cut_short)
    assert cut == [32.9, 52.9, 61.0, 67.0]

    portfolio = Portfolio(starting_cash=1000.0, real_desk=True)
    by_key = {(r.occ_symbol, r.bought_at): r for r in census.counted}
    seen = 0
    for fill in fills:
        if fill.venue != "webull":
            continue
        from tbot.broker.base import Fill as BookFill
        portfolio.apply_fill(
            BookFill(occ_symbol=fill.occ_symbol, quantity=fill.quantity, price=fill.price,
                     fees=fill.fees, filled_at=fill.filled_at, venue=fill.venue),
            fill_key=f"k{seen}")
        seen += 1
        if fill.quantity < 0:
            continue
        pos = portfolio.positions[fill.occ_symbol]
        mine = by_key[(fill.occ_symbol, fill.filled_at)]
        assert len(pos.lots) == mine.lot_no == pos.quantity
        assert pos.opened_at == mine.position_opened_at
        assert pos.lots[-1].filled_at == mine.bought_at and pos.lots[-1].price == mine.price
    assert seen == 88


# --------------------------------------------------------------------------- the clock-cut flag
@pytest.mark.parametrize("reason", ["session_end", "target", "stop", "theta", "trail", "expiry"])
def test_the_clock_cut_flag_fired_on_an_exit_that_was_not_the_time_rule(reason):
    """A younger lot sold by the session-end flatten, a target, a stop or THETA was sold by a
    whole-position rule the lot clock never touches. Only the TIME rule runs on the age."""
    fills = [buy("b1", et(28, 14, 0)), sell("s1", et(28, 15, 40, 8), 1.1)]
    (lot,) = census_of(fills, {"s1": decided(et(28, 15, 40), reason)}).counted
    assert lot.own_age_trading_min == pytest.approx(100.0)
    assert lot.clock_cut_short_minutes == 0.0
    assert not lot.clock_was_cut_short


def test_a_clock_cut_second_lot_with_a_two_minute_gap_was_reported_as_cut_short():
    """The 25 Sep 11:58 shape: a second lot 2.3 minutes after the first, sold by TIME at 121.2
    minutes of its own. It served its two hours, so nothing was cut. A lot 30 seconds under
    the limit is not cut short either (less than a minute), and one minute under is."""
    fills = [buy("b1", et(25, 11, 56, 40)), buy("b2", et(25, 11, 58, 55), 0.83),
             sell("s1", et(25, 13, 57, 0, ), 0.9), sell("s2", et(25, 14, 0, 6), 0.8)]
    decisions = {"s1": decided(et(25, 13, 56, 55), "time"),
                 "s2": decided(et(25, 14, 0, 0), "time")}
    _first, second = census_of(fills, decisions).counted
    assert second.own_age_trading_min == pytest.approx(121.083333, abs=1e-4)
    assert second.position_age_trading_min > 123
    assert second.clock_cut_short_minutes == 0.0 and not second.clock_was_cut_short

    for age_s, expected in ((119 * 60 + 30, 0.0), (119 * 60, 1.0), (60 * 60, 60.0)):
        bought = et(28, 10, 0)
        decision = bought + dt.timedelta(seconds=age_s)
        (lot,) = census_of([buy("b", bought), sell("s", decision + dt.timedelta(seconds=8), 0.9)],
                           {"s": decided(decision, "time")}).counted
        assert lot.clock_cut_short_minutes == pytest.approx(expected), age_s
        assert lot.clock_was_cut_short is (expected > 0)


def test_the_clock_cut_flag_read_an_unknown_reason_or_time_as_zero():
    """Unknown is not zero. A sale whose decision time or reason was not recorded cannot be
    called cut short and cannot be called not cut short: the figure is ``None``."""
    base = [buy("b", et(28, 10, 0)), sell("s", et(28, 10, 30, 8), 0.9)]
    (no_time,) = census_of(base, {"s": decided(None, "time")}).counted
    (no_reason,) = census_of(base, {"s": decided(et(28, 10, 30), None)}).counted
    (no_decision,) = census_of(base, {}).counted
    for lot in (no_time, no_reason, no_decision):
        assert lot.clock_cut_short_minutes is None
        assert not lot.clock_was_cut_short
    assert no_time.own_age_trading_min is None and no_time.position_age_trading_min is None
    assert no_reason.own_age_trading_min == pytest.approx(30.0)
    assert no_decision.sold_at == et(28, 10, 30, 8) and no_decision.decided_at is None


# --------------------------------------------------------------------------- shapes of the ledger
def test_the_lot_census_made_a_two_contract_buy_into_an_add_on():
    """One two-contract buy is two units of ONE purchase: same lot number, not an add-on."""
    census = census_of([buy("b", et(28, 10, 0), qty=2, fees=0.10),
                        sell("s", et(28, 10, 30, 5), qty=1, fees=0.07)],
                       {"s": decided(et(28, 10, 30), "target")})
    first, second = census.counted
    assert (first.lot_no, second.lot_no) == (1, 1)
    assert census.summary().add_ons == 0
    assert first.sold_at is not None and second.sold_at is None
    assert first.buy_fee == pytest.approx(0.05) and first.sell_fee == pytest.approx(0.07)


def test_the_lot_census_matched_a_sell_to_a_lot_that_was_never_bought():
    """A sell with nothing open is reported, never dropped without a word and never invented
    into a lot (the ledger window can start after the buy)."""
    census = census_of([sell("s", et(28, 10, 30)), buy("b", et(28, 11, 0))])
    assert [f.order_id for f in census.unmatched_sells] == ["s"]
    assert len(census.counted) == 1 and census.summary().unmatched_sells == 1


def test_the_lot_census_counted_a_flat_gap_as_one_position():
    """A position is the quantity between two flat moments. The second buy after a full sell
    opens a NEW position: lot number 1 again, and the position clock restarts."""
    fills = [buy("b1", et(28, 10, 0)), sell("s1", et(28, 10, 30, 5)),
             buy("b2", et(28, 11, 0)), buy("b3", et(28, 11, 5), occ=OCC2)]
    one, two, three = census_of(fills, {"s1": decided(et(28, 10, 30), "target")}).counted
    assert (one.position_no, two.position_no, three.position_no) == (1, 2, 3)
    assert (one.lot_no, two.lot_no, three.lot_no) == (1, 1, 1)
    assert two.position_opened_at == et(28, 11, 0)


def test_the_lot_census_changed_after_a_restart():
    """Nothing is kept between calls: a census of the same ledger, built again from fresh rows
    after a restart (here, through a JSON round trip of the rows), is identical."""
    fills, decisions = two_lots_both_sold_by_time()
    first = census_of(fills, decisions)
    fresh_fills = lc.fills_from_rows(json.loads(json.dumps(lc.fills_to_rows(fills))))
    fresh_decisions = lc.decisions_from_rows(json.loads(json.dumps(
        lc.decisions_to_rows(decisions))))
    second = census_of(fresh_fills, fresh_decisions)
    assert second.counted == first.counted
    assert [r.position_no for r in second.counted] == [1, 1]     # not 2, 2


def test_the_lot_census_listed_another_venues_lot_without_a_fill_time_as_skipped():
    """``skipped`` is the counted venue's buys with no fill time. A simulator buy with no fill time
    belongs to a different counterparty: it is neither a lot (it has no clock) nor one of the
    Webull lots we could not date, and listing it there would put a simulator row in a Webull
    count."""
    fills = [buy("sim", None, venue="simulator", occ=OCC2),
             buy("unk", None, venue=None, occ=OCC2),
             buy("web", None, venue="webull")]
    census = census_of(fills)
    assert [f.order_id for f in census.skipped] == ["web"]
    assert census.counted == () and census.excluded == ()
    assert census.summary().skipped_no_fill_time == 1


def test_the_lot_census_guessed_the_zone_of_a_naive_time():
    """A naive timestamp is an error, not a default-to-UTC (CLAUDE.md section 1)."""
    naive = dt.datetime(2026, 9, 28, 10, 0)
    with pytest.raises(ValueError, match="timezone"):
        census_of([buy("b", naive)])
    with pytest.raises(ValueError, match="timezone"):
        census_of([buy("b", et(28, 10, 0)), sell("s", et(28, 10, 30))],
                  {"s": decided(dt.datetime(2026, 9, 28, 10, 29), "time")})
    with pytest.raises(ValueError, match="timezone"):
        lc.decisions_from_events([("o", "2026-09-28T10:29:00", "{}")])


def test_the_lot_census_read_the_limit_from_a_default_instead_of_its_caller():
    """``max_hold_hours`` is a parameter: the same fills cut short at a 2 hour limit are not at
    a 1 hour limit (and a limit is positive)."""
    fills = [buy("b", et(28, 10, 0)), sell("s", et(28, 11, 30, 8), 0.9)]
    decisions = {"s": decided(et(28, 11, 30), "time")}
    (two,) = census_of(fills, decisions, hours=2.0).counted
    (one,) = census_of(fills, decisions, hours=1.0).counted
    assert two.clock_cut_short_minutes == pytest.approx(30.0)
    assert one.clock_cut_short_minutes == 0.0
    with pytest.raises(ValueError, match="positive"):
        census_of(fills, decisions, hours=0.0)


# --------------------------------------------------------------------------- reading the events
def test_the_decision_reader_took_a_later_event_for_the_decision_or_lost_the_reason():
    """The decision is the order's FIRST event; the reason is the exit meta on whichever
    event carries it (the venue writes it on the filled event). A payload that is not JSON
    is ignored, not guessed at."""
    events = [
        ("s1", "2026-09-28T15:48:13+00:00", json.dumps({"quantity": 1})),
        ("s1", "2026-09-28T15:48:21+00:00",
         json.dumps({"meta": {"exit": True, "reason": "time", "detail": "held 2.0 trading hours"}})),
        ("b1", "2026-09-28T13:47:00+00:00", json.dumps({"meta": {"exit": False}})),
        ("s2", "2026-09-28T15:49:00+00:00", "not json"),
        ("s2", "2026-09-28T15:48:50+00:00", None),
    ]
    got = lc.decisions_from_events(events)
    assert got["s1"] == ExitDecision(dt.datetime(2026, 9, 28, 15, 48, 13, tzinfo=dt.UTC), "time")
    assert got["b1"].reason is None
    assert got["s2"] == ExitDecision(dt.datetime(2026, 9, 28, 15, 48, 50, tzinfo=dt.UTC), None)


def test_add_trading_hours_counted_the_night_and_the_weekend():
    """A lot's own deadline is its fill plus the limit in TRADING time: Friday 15:00 plus two
    hours is Monday 10:30; July 3 2026 (a full closure) does not count as a session."""
    assert lc.add_trading_hours(et(25, 15, 0), 2.0) == et(28, 10, 30)
    assert lc.add_trading_hours(et(28, 10, 21), 2.0) == et(28, 12, 21)
    assert lc.add_trading_hours(et(2, 15, 30, month=7), 2.0) == et(6, 11, 0, month=7)
    # a start before the open begins counting at the open
    assert lc.add_trading_hours(et(28, 8, 0), 1.0) == et(28, 10, 30)
    assert lc.add_trading_hours(et(28, 10, 0), 0.0) == et(28, 10, 0)
    with pytest.raises(ValueError, match="timezone"):
        lc.add_trading_hours(dt.datetime(2026, 9, 28, 10, 0), 1.0)
    # a negative limit has no deadline: it is refused, not walked backwards to a time before the fill
    with pytest.raises(ValueError, match="negative"):
        lc.add_trading_hours(et(28, 10, 0), -1.0)


# --------------------------------------------------------------------------- the money path
def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            # ``from . import lot_clock`` has no module name: the dots alone are the base
            base = "." * node.level + (node.module or "")
            if node.module:
                out.add(base)
            out.update(f"{base}.{a.name}" if node.module else f"{base}{a.name}"
                       for a in node.names)
    return out


def _names_the_lot_clock(path: Path) -> bool:
    """True if the file imports the module by any spelling: ``import``, ``from ... import``
    (absolute or relative) or a dotted name handed to ``importlib``/``__import__`` as a string."""
    tree = ast.parse(path.read_text())
    strings = {n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    return (any(name.endswith("lot_clock") or ".lot_clock" in name or name == "lot_clock"
                for name in _imports(path))
            or any("lot_clock" in text for text in strings))


def test_the_money_path_imported_the_lot_clock_observation():
    """The census observes; it must never reach a decision. None of the files that decide what
    the bot buys, sells or sizes imports it (the verifier also reads ``git diff --stat``)."""
    for name in ("engine.py", "risk/exits.py", "risk/portfolio.py", "config.py",
                 "app.py", "risk/rules.py"):
        path = ROOT / "src" / "tbot" / name
        assert path.exists(), name
        assert not _names_the_lot_clock(path), f"{name} imports risk/lot_clock.py"


def test_the_import_check_can_see_an_import_of_the_lot_clock(tmp_path):
    """The check above must be able to fail: it sees every spelling of the import, absolute,
    relative and by string."""
    for text in ("import tbot.risk.lot_clock\n", "from tbot.risk import lot_clock\n",
                 "from tbot.risk.lot_clock import build_lot_census\n",
                 "from . import lot_clock\n", "from .lot_clock import build_lot_census\n",
                 "from .. import lot_clock\n", "import importlib\n"
                 "importlib.import_module('tbot.risk.lot_clock')\n",
                 "__import__('tbot.risk.lot_clock')\n"):
        f = tmp_path / "x.py"
        f.write_text(text)
        assert _names_the_lot_clock(f), text
    for text in ("from tbot.risk.exits import should_exit\n", "from . import exits\n",
                 "import importlib\nimportlib.import_module('tbot.risk.exits')\n"):
        f.write_text(text)
        assert not _names_the_lot_clock(f), text


def test_the_lot_census_read_the_clock_or_the_disk():
    """Pure: no I/O, no clock, no configuration. It may import the standard library, the
    exchange calendar and the exits module's trading-hours helper, and nothing that can
    reach a network, a database or an order."""
    allowed_prefixes = ("__future__", "dataclasses", "datetime", "json", "collections",
                        "typing", "tbot.market_calendar", "tbot.risk.exits", "tbot.compute.timeto",
                        "collections.abc")
    for imp in _imports(MODULE):
        assert imp.startswith(allowed_prefixes), imp
    source = MODULE.read_text()
    for forbidden in ("open(", "sqlite3", "load_config", "os.environ", ".now(", "time.time",
                      "datetime.today", "urlopen", "requests", "socket", "ExitRules(",
                      "TradeClient", "webull.trade"):
        assert forbidden not in source, forbidden
    assert re.search(r"\butcnow\b", source) is None
