"""W3 additions (27 Nov 2026, gap report items 2 and 3, register box #44 C8): his target in the evening table, and the rules-only record apart from his
hand Sells.

THE MISTAKE. The table answered "which stop is better" in dollars of lots and never said what he asked for: how many PAPER DAYS won and how many lost,
with the uncertainty that six days carry (2 of 6, an exact interval of 4% to 78%), next to the net money, the worst lot and the worst day. And a figure
for "the strategy" that pooled the lots the rules sold (-$571 on 30 lots, 19 to 27 Nov) with the lots he sold by hand (+$349 on 6 lots) read as a
different strategy from either.

Each test is named after a way this could have been built wrong. No network, no write outside ``tmp_path``.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "research" / "target_record.py"


def tr():
    import tbot.research.target_record as module

    return module


def _day(n: int) -> dt.date:
    d, i = dt.date(2026, 11, 30), 0
    while True:
        if d.weekday() < 5:
            if i == n:
                return d
            i += 1
        d += dt.timedelta(days=1)


def _lot(n: int, net: float, hand: bool = False):
    return tr().RealLot(day=_day(n), net=net, hand_sale=hand)


def test_the_interval_was_the_normal_approximation():
    """An exact (Clopper-Pearson) 95% interval: 2 of 6 is 4% to 78%, and the edges 0 of n and n of n are one-sided, never negative or over 1."""
    m = tr()
    lo, hi = m.clopper_pearson(2, 6)
    assert lo == pytest.approx(0.0433, abs=0.0006) and hi == pytest.approx(0.7777, abs=0.0006)
    lo0, hi0 = m.clopper_pearson(0, 6)
    assert lo0 == 0.0 and hi0 == pytest.approx(0.4593, abs=0.0006)
    lo6, hi6 = m.clopper_pearson(6, 6)
    assert hi6 == 1.0 and lo6 == pytest.approx(0.5407, abs=0.0006)
    assert m.clopper_pearson(0, 0) is None
    with pytest.raises(ValueError):
        m.clopper_pearson(7, 6)


def test_a_day_was_counted_from_one_lot_and_not_from_the_days_net():
    """A day wins when the day's NET is above zero: a +$300 lot and a -$400 lot is a losing day, not a won lot and a lost lot."""
    m = tr()
    rec = m.target_record([_lot(0, 300.0), _lot(0, -400.0), _lot(1, 50.0), _lot(2, -10.0)])
    a = rec.account
    assert (a.days, a.won, a.lost, a.flat) == (3, 1, 2, 0)
    assert a.net == pytest.approx(-60.0) and a.worst_lot == pytest.approx(-400.0) and a.worst_day == pytest.approx(-100.0)


def test_a_flat_day_was_called_a_win_or_a_loss():
    """A day that nets exactly zero is neither: it is in the days, not in the won, not in the lost, and the text says so."""
    m = tr()
    rec = m.target_record([_lot(0, 10.0), _lot(0, -10.0), _lot(1, 5.0)])
    a = rec.account
    assert (a.days, a.won, a.lost, a.flat) == (2, 1, 0, 1)
    assert "1 flat" in "\n".join(m.render_target_lines(rec))


def test_the_nineteen_to_twenty_seven_november_figure_was_not_reproduced():
    """The gap report's own figure: 6 days, 2 won, an interval of 4% to 78%; the text prints the count, the share, the interval and its method."""
    m = tr()
    nets = [-120.0, 60.0, -200.0, -90.0, 80.0, -150.0]
    rec = m.target_record([_lot(i, n) for i, n in enumerate(nets)])
    a = rec.account
    assert (a.days, a.won, a.lost) == (6, 2, 4)
    text = "\n".join(m.render_target_lines(rec))
    assert "2 of 6 days" in text and "4% to 78%" in text and "exact" in text and "33%" in text
    assert "net -$420.00" in text and "worst lot -$200.00" in text and "worst day -$200.00" in text


def test_the_rules_only_record_was_pooled_with_his_hand_sells():
    """The lots the rules sold and the lots he sold by hand are two records: each has its own lots, net, days, worst lot and worst day; the rules
    row never contains a hand lot and the hand row never contains a rule lot. The account row says it is both, and says the rows below are the same lots apart."""
    m = tr()
    rules = [_lot(i % 6, -571.0 / 30) for i in range(30)]
    hand = [_lot(i % 6, 349.0 / 6, hand=True) for i in range(6)]
    rec = m.target_record([*rules, *hand])
    assert rec.rules.lots == 30 and rec.rules.net == pytest.approx(-571.0) and rec.hand.lots == 6 and rec.hand.net == pytest.approx(349.0)
    assert rec.account.lots == 36 and rec.account.net == pytest.approx(-222.0)
    text = m.render_target_lines(rec)
    rule_line = next(line for line in text if line.startswith("| Lots the rules sold"))
    hand_line = next(line for line in text if line.startswith("| Lots he sold by hand"))
    assert "30" in rule_line and "-$571.00" in rule_line and "36" not in rule_line and "349" not in rule_line
    assert "6" in hand_line and "+$349.00" in hand_line and "36" not in hand_line and "571" not in hand_line
    account_line = next(line for line in text if line.startswith("| The account as it traded"))
    assert "36" in account_line and "-$222.00" in account_line
    assert any("the same lots, apart" in line for line in text)


def test_a_record_with_no_hand_sell_printed_a_hand_figure():
    """No hand Sell at all: the row says 'none', never '+$0.00 on 0 lots' (unknown is not zero), and no interval is invented for no days."""
    m = tr()
    rec = m.target_record([_lot(0, -10.0), _lot(1, 20.0)])
    line = next(line for line in m.render_target_lines(rec) if line.startswith("| Lots he sold by hand"))
    assert "none" in line and "$0.00" not in line and "%" not in line
    assert rec.hand.interval is None and rec.hand.lots == 0


def test_the_target_record_json_lost_a_key():
    m = tr()
    rec = m.target_record([_lot(0, -10.0), _lot(1, 20.0, hand=True)])
    js = m.target_json(rec)
    assert set(js) >= {"account", "rules", "hand", "method", "basis"}
    for part in ("account", "rules", "hand"):
        assert set(js[part]) >= {"lots", "net", "days", "won", "lost", "flat", "share", "interval", "worst_lot", "worst_day"}
    assert js["method"].startswith("Clopper-Pearson exact 95%") and "after fees" in js["basis"]
    assert js["hand"]["lots"] == 1 and js["rules"]["lots"] == 1


def test_a_day_was_dated_by_the_utc_day():
    """The caller hands Eastern dates; a lot with an aware stamp is read by its Eastern day, never its UTC date (a 21:30 ET close is the same day)."""
    m = tr()
    from tbot.market_calendar import ET

    stamp = dt.datetime(2026, 11, 30, 21, 30, tzinfo=ET)
    lot = m.real_lot_from(stamp, net=-5.0, hand_sale=False)
    assert lot.day == dt.date(2026, 11, 30)
    with pytest.raises(ValueError):
        m.real_lot_from(dt.datetime(2026, 11, 30, 21, 30), net=1.0, hand_sale=False)


def test_the_target_record_reached_the_live_desk():
    """Offline research code: no engine, app, broker, dashboard, storage, config, I/O, clock or random number."""
    tree = ast.parse(MODULE.read_text())
    imported = {(n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    banned = ("tbot.engine", "tbot.app", "tbot.broker", "tbot.web", "tbot.paper_trading.web", "tbot.storage", "tbot.paper_trading.storage", "tbot.shadow_learning.storage", "tbot.config", "tbot.ops", "sqlite3", "subprocess", "socket", "random", "scipy")
    assert not [i for i in imported if i.startswith(banned)], imported
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert not names & {"read_text", "read_bytes", "open", "loads", "now", "today", "utcnow"}, names


# ------------------------------------------------------------------------------------------ the seam for a third arm
def test_a_watch_only_record_was_built_into_the_table():
    """The seam, not the arm: a record handed to ``build_day`` is printed under its own heading as WATCH-ONLY, with its own lines and JSON, and
    never adds a dollar to any arm or to the ranking. With no record handed, nothing about it is printed."""
    from tests._evening_arms_support import MON, ea, flat, lot

    m = ea()
    lt = lot(held=flat(8.0), after=())
    settings = {"long_term_stop_fraction": 0.10, "long_term_take_profit_fraction": 0.15}
    plain = m.build_day(MON, [lt], settings=settings)
    assert "Spread-aware pick" not in "\n".join(m.render_lines(plain))
    record = m.WatchRecord(name="spread-aware-pick", title="Spread-aware pick (watch-only record)", lines=("3 candidates read; none bought.",),
                           json={"candidates": 3})
    day = m.build_day(MON, [lt], settings=settings, records=[record])
    text = "\n".join(m.render_lines(day))
    assert "Spread-aware pick (watch-only record)" in text and "3 candidates read; none bought." in text
    assert m.to_json(day)["records"] == {"spread-aware-pick": {"title": record.title, "watch_only": True, "lines": list(record.lines), "json": {"candidates": 3}}}
    assert m.to_json(plain)["records"] == {}
    assert [m.totals(day.rows, a, "next").net for a in ("LIVE", "REF15")] == [m.totals(plain.rows, a, "next").net for a in ("LIVE", "REF15")]


def test_the_arms_were_ranked_by_one_measure():
    """Every printed comparison is ranked by net money, then the worst lot and the worst day, then the share of winning days; the order is
    printed with the ranking key, and a tie keeps the arm order."""
    from tests._evening_arms_support import MON, ea

    m = ea()
    # X and Y tie on net; X has the better worst lot and the worse worst day, so only the worst lot (before the worst day) puts X first
    rows = [("A", -50.0, -50.0, -50.0, 0.4), ("B", 10.0, -100.0, -100.0, 0.5), ("C", 10.0, -20.0, -90.0, 0.2), ("D", 10.0, -20.0, -30.0, 0.1),
            ("E", 10.0, -20.0, -30.0, 0.3), ("X", 10.0, -10.0, -90.0, 0.1), ("Y", 10.0, -50.0, -20.0, 0.1)]
    ranked = m.rank_arms([m.RankKey(name, net, wl, wd, share) for name, net, wl, wd, share in rows])
    assert [k.name for k in ranked] == ["X", "E", "D", "C", "Y", "B", "A"]
    assert MON is not None


def test_the_script_printed_his_target_and_kept_the_hand_sells_apart(tmp_path):
    """``_arms_report`` hands the real round trips to the target record: the section starts with his target, the JSON has the three records, and a
    lot he sold by hand is in the hand record only."""
    from tests.test_evening_arms_script import SETTINGS, _book, _inputs, _paths, _script, _trip

    script = _script()
    days = [dt.date(2026, 11, 30), dt.date(2026, 12, 1)]
    trips = [_trip(days[0], entry_order="o1"), _trip(days[1], entry_order="o2", reason="operator_manual")]
    paths = {}
    for t in trips:
        paths.update(_paths(t))
    report = script._arms_report(days[-1], trips=trips, lot_paths=paths, settings=SETTINGS, data_dir=tmp_path, out_dir=tmp_path / "rd",
                                 book_for=lambda d, occs: (_book(d), None), inputs=_inputs(days))
    text = "\n".join(report.lines)
    assert "His target" in text and "winning days" in text and "Lots he sold by hand" in text
    target = report.json["target"]
    assert (target["rules"]["lots"], target["hand"]["lots"], target["account"]["lots"]) == (1, 1, 2)
    assert target["account"]["days"] == 2 and target["account"]["won"] == 0
