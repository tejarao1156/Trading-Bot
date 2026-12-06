"""F13 (24 Nov 2026; plan row 205, gap C1): the desk's plain and mirror what-if rows, printed apart.

THE MISTAKE. The signal desk writes, for each view that clears the shadow bar, a plain what-if row (``<tag>_below_bar``) and a
mirror row (``<tag>_inverted_below_bar``): the OPPOSITE bet on the other contract. The review swept both into ONE set of
independent windows. When a plain row and a mirror row had the same ``(resolve_after, cycle_at)``, the shared sweep kept the one
that came FIRST IN THE INPUT, so the pooled money figure was a fact about the order the ledger gave the rows. On the ledger of 23
Nov 2026, over 300 random shuffles of the SAME rows: 20 Nov gave +$205 (157 times) or -$25 (143 times); 23 Nov gave -$62 or
-$77. The plain stream alone and the mirror stream alone had one outcome each. A day file printed one of the two as "the desk's
net". The mirror won 4 of 4 windows (+$547) on the down-trend of 20 Nov while the plain rows lost 6 of 6 (-$162): a fact about one
day, never "invert the desk".

The fix prints the two streams apart (no pooled desk money figure exists any more) and puts every sweep of the review in a TOTAL
order, so a tie inside one stream is also settled by the rows and not by the load order. ``DayPractice.n``, ``traded`` and
``label`` (the first verdict's and rule 4's "did it trade") are the union's window COUNT and do not move: a count does not depend
on the order (tied rows are the same interval).

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import itertools
import os
import pathlib
import random
import sqlite3
import warnings

import pytest

from tbot.research import eod_review as er
from tbot.research import rule_review as rr
from tbot.research import rule_review_record as rec
from tbot.storage.shadow import load_shadow_predictions
from tests.eod_review_fixture import prediction
from tests.test_daily_rule_review_rules import DAY, WINDOW, at

SRC = pathlib.Path(rr.__file__).resolve().parents[1]
PLAIN = "mean_reversion_below_bar"
MIRROR = "mean_reversion_inverted_below_bar"
CALL = "TSLA261204C00400000"
PUT = "TSLA261204P00400000"


def _desk(day, hour, minute=0, *, pnl, rid, mirror=False, occ=None, signal=None):
    """A graded desk what-if row; a mirror row is the opposite bet, so another contract."""
    return prediction(at=at(day, hour, minute), rid=rid, signal=signal or (MIRROR if mirror else PLAIN), risk_allowed=False,
                      refusing_rule="BELOW_SHADOW_BAR", pnl=pnl, resolution="WIN" if pnl > 0 else "LOSS",
                      occ=occ or (PUT if mirror else CALL), right="P" if mirror else "C")


def _twentieth():
    """The shape of 20 Nov: at each of several times a plain row and its mirror tie on ``(resolve_after, cycle_at)``; the plain
    rows lose and the mirror rows win."""
    rows = []
    for i, hour in enumerate((10, 11, 12, 13)):
        rows.append(_desk(DAY, hour, pnl=-40.0 - i, rid=10 + i))
        rows.append(_desk(DAY, hour, pnl=130.0 + i, rid=20 + i, mirror=True))
    return rows


def _practice(rows):
    return rr.window_practice(rows, [DAY])[("signal_desk", DAY)]


def _fields(p):
    return (p.what_if_n, p.what_if_wins, p.what_if_net, p.mirror_n, p.mirror_wins, p.mirror_net, p.n, p.traded, p.label, p.pooled_n)


# ------------------------------------------------------------------------------------------------ the order dependence
def test_the_desks_pooled_net_depended_on_the_row_order():
    """The same rows in every input order give the same figures, the same cell and the same JSON. No pooled money figure exists."""
    rows = _twentieth()
    seen = set()
    cells = set()
    for order in (rows, list(reversed(rows)), sorted(rows, key=lambda r: r.signal), sorted(rows, key=lambda r: r.signal, reverse=True)):
        p = _practice(order)
        seen.add(_fields(p))
        cells.add(rec.practice_cell(p))
    assert len(seen) == 1 and len(cells) == 1, (seen, cells)
    p = _practice(rows)
    assert (p.what_if_n, p.what_if_wins, round(p.what_if_net, 2)) == (4, 0, -166.0)
    assert (p.mirror_n, p.mirror_wins, round(p.mirror_net, 2)) == (4, 4, 526.0)
    assert p.n == 4 and p.pooled_n == 4, "the union's window count: the ties are the same interval"
    for shuffled in range(60):
        order = rows[:]
        random.Random(shuffled).shuffle(order)
        assert _fields(_practice(order)) == _fields(p), shuffled


def test_the_desks_plain_and_mirror_rows_were_added_into_one_figure():
    """Section 1 and the JSON carry the two apart; ``what_if_net`` is the plain stream; the pooled figure of either order is
    nowhere in the cell."""
    rows = _twentieth()
    p = _practice(rows)
    cell = rec.practice_cell(p)
    assert cell == ("what-if n=4 w0 -$166.00; mirror (the opposite bet; not the desk's trade) n=4 w4 +$526.00"), cell
    for pooled in ("+$360.00", "-$166.00 +$526.00", "+$130.00", "-$40.00"):
        assert pooled not in cell.replace("-$166.00", "").replace("+$526.00", ""), pooled
    assert p.net == p.what_if_net == pytest.approx(-166.0), "the desk's figure is its plain stream"
    js = rec._mirror_json(p)
    assert js == {"n": 4, "wins": 4, "net": 526.0, "what": "the opposite bet; not the desk's trade"}


def test_the_mirror_figure_was_printed_without_its_wins_or_its_noise_label():
    """Section 1b says how many of the mirror windows were right and whether the figure is noisy; the JSON carries the wins."""
    practice = rr.window_practice(_twentieth(), WINDOW)
    sample = rr.window_money(practice, "signal_desk", WINDOW)
    assert (sample.mirror_n, sample.mirror_wins, sample.mirror_net) == (4, 4, 526.0)
    text = rr.money_text(sample)
    assert ("mirror rows (the opposite bet; reported apart, never counted): n=4, 4 right, net +$526.00 before fees, noisy"
            in text), text
    assert rec._sample_json(sample)["mirror_wins"] == 4
    money = practice[("signal_desk", DAY)].money
    assert money.mirror_wins == 4 and rec._day_money_json(practice[("signal_desk", DAY)])["mirror_wins"] == 4


def test_a_mirror_stream_was_called_the_desks_trades():
    """The words "the opposite bet; not the desk's trade" are in the section 1 cell, in section 1b and in the day's line."""
    day = _day_record(_twentieth())
    md = rec.render_markdown(day)
    section1 = md[md.index("## 1. "):md.index("## 1b.")]
    section1b = md[md.index("## 1b."):md.index("## 2")] if "## 2" in md else md[md.index("## 1b."):]
    assert "the opposite bet; not the desk's trade" in section1
    assert "the opposite bet; reported apart, never counted" in section1b
    today = md[md.index("### `signal_desk`"):]
    assert "mirror (the opposite bet; not the desk's trade) n=4, 4 right" in today


def test_a_tie_inside_one_stream_chose_by_load_order():
    """Two PLAIN rows on different contracts that tie on ``(resolve_after, cycle_at)``: 200 shuffles give one figure."""
    rows = [_desk(DAY, 10, pnl=25.0, rid=1, occ="TSLA261204C00400000"), _desk(DAY, 10, pnl=-15.0, rid=2, occ="TSLA261204C00405000"),
            _desk(DAY, 12, pnl=-5.0, rid=3), _desk(DAY, 12, pnl=60.0, rid=4, occ="TSLA261204C00410000")]
    outcomes = set()
    for seed in range(200):
        order = rows[:]
        random.Random(seed).shuffle(order)
        p = _practice(order)
        outcomes.add((p.what_if_n, p.what_if_wins, p.what_if_net))
    assert len(outcomes) == 1, outcomes


def test_the_tie_break_dropped_the_signal():
    """The documented key puts the SIGNAL before the contract. Two rows tie on ``(resolve_after, cycle_at)``; the one with the earlier
    signal name sits on the LATER contract and the higher id, so a key without ``signal`` would keep the other row (the review's surviving
    mutant: still total and order-free, so only a two-signal tie can see it)."""
    a = prediction(at=at(DAY, 10, 0), rid=9, signal="aaa_below_bar", risk_allowed=False, pnl=5.0, occ="TSLA261204C00410000")
    b = prediction(at=at(DAY, 10, 0), rid=1, signal="zzz_below_bar", risk_allowed=False, pnl=-5.0, occ="TSLA261204C00400000")
    for order in ([a, b], [b, a]):
        assert [r.signal for r in er.independent_rows_in_total_order(order)] == ["aaa_below_bar"]


def test_the_sweep_total_key_was_not_total():
    """Rows that tie on ``(resolve_after, cycle_at)`` AND signal, on different contracts or in different tables, are still ordered
    by the rows: every permutation of the input gives the same kept rows."""
    a = prediction(at=at(DAY, 10, 0), rid=1, signal=PLAIN, risk_allowed=False, pnl=5.0, occ="TSLA261204C00400000")
    b = prediction(at=at(DAY, 10, 0), rid=2, signal=PLAIN, risk_allowed=False, pnl=-5.0, occ="TSLA261204C00405000")
    c = dataclasses.replace(a, table="long_term_prediction", id=1, pnl_dollars=9.0)
    d = dataclasses.replace(b, id=3, pnl_dollars=7.0)                        # the same contract and key as b, another id
    kept = set()
    for perm in itertools.permutations([a, b, c, d]):
        kept.add(tuple((r.table, r.id) for r in er.independent_rows_in_total_order(perm)))
    assert len(kept) == 1, kept
    assert len(kept.pop()) == 1, "one window: they are all the same interval"


def test_the_tie_break_was_not_the_documented_key():
    """The documented rule is ``(resolve_after, cycle_at, signal, occ_symbol, table, id)``: of two rows that tie on the first
    three, the alphabetically first CONTRACT is kept, whatever ids the rows have. A key that fell to the id too soon would keep
    the row the database wrote first, which is another fixed rule but not the one the docstring and the entry state."""
    first = prediction(at=at(DAY, 10, 0), rid=9, signal=PLAIN, risk_allowed=False, pnl=5.0, occ="TSLA261204C00400000")
    second = prediction(at=at(DAY, 10, 0), rid=1, signal=PLAIN, risk_allowed=False, pnl=-5.0, occ="TSLA261204C00405000")
    for order in ([first, second], [second, first]):
        assert [r.occ_symbol for r in er.independent_rows_in_total_order(order)] == ["TSLA261204C00400000"]


def test_the_desks_mirror_row_displaced_a_plain_window_in_the_pooled_sweep():
    """A mirror row at 10:00 and a plain row at 10:30 overlap. Swept together the mirror (the earlier end) is kept and the PLAIN
    window is dropped: the desk's figure would have been the opposite bet's. Swept apart, the plain window is the plain figure."""
    mirror = _desk(DAY, 10, 0, pnl=50.0, rid=1, mirror=True)
    plain = _desk(DAY, 10, 30, pnl=-20.0, rid=2)
    for order in ([mirror, plain], [plain, mirror]):
        p = _practice(order)
        assert (p.what_if_n, p.what_if_wins, p.what_if_net) == (1, 0, -20.0), "the desk's figure is its plain window"
        assert (p.mirror_n, p.mirror_wins, p.mirror_net) == (1, 1, 50.0)
        assert p.n == 1 and p.pooled_n == 1, "the union is still ONE window: 'did it trade' did not move"


def test_a_row_the_sweep_cannot_place_stopped_the_total_order():
    """A naive stamp or a missing time is excluded and counted by the shared sweep (it never raises): the total order must not
    raise on it either."""
    good = _desk(DAY, 10, pnl=5.0, rid=1)
    naive = dataclasses.replace(_desk(DAY, 11, pnl=5.0, rid=2), cycle_at=dt.datetime(2026, 11, 23, 11, 0))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert [r.id for r in er.independent_rows_in_total_order([naive, good])] == [1]
    assert er.independent_rows_in_total_order([]) == []


def test_a_review_module_called_the_shared_sweeper_directly():
    """No review module may call ``tbot.learning.shadow.independent_rows`` itself: each goes through
    ``independent_rows_in_total_order``, which is the one place that calls it."""
    offenders = []
    for name in ("eod_review", "rule_review", "trade_book", "rule_review_record", "practice_splits"):
        tree = ast.parse((SRC / "research" / f"{name}.py").read_text())
        for fn in ast.walk(tree):
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
                if called != "independent_rows":
                    continue
                inside = [p.name for p in ast.walk(tree) if isinstance(p, ast.FunctionDef)
                          and any(n is node for n in ast.walk(p))]
                if not (name == "eod_review" and "independent_rows_in_total_order" in inside):
                    offenders.append(f"{name}.py:{node.lineno}")
    assert offenders == [], offenders


# ------------------------------------------------------------------------------------------------ the first verdict
def test_a_mirror_only_day_changed_the_first_verdict():
    """A day with mirror rows and no plain row still counts as a day the desk "traded" (open question (a): the default keeps
    today's rule): ``traded``, ``label`` and ``n`` are what they were, and the cell shows the plain stream empty."""
    p = _practice([_desk(DAY, 10, pnl=30.0, rid=1, mirror=True), _desk(DAY, 12, pnl=-8.0, rid=2, mirror=True)])
    assert p.traded and p.label == "what-if" and p.n == 2 and p.pooled_n == 2
    assert (p.what_if_n, p.mirror_n, p.mirror_wins) == (0, 2, 1)
    # the review of 24 Nov (F13 finding 1): an empty plain stream is "none", never "n=0 w0 +$0.00" (a net nobody measured)
    assert rec.practice_cell(p) == ("what-if: none (no plain window); mirror (the opposite bet; not the desk's trade) n=2 w1 +$22.00")


def test_a_mirror_only_day_printed_a_zero_for_the_plain_stream():
    """The review of 24 Nov, F13 finding 1: on a day with mirror rows only the cell read ``what-if n=0 w0 +$0.00``, and the day's line
    ``what-if n=0, net +$0.00``. The ``+$0.00`` is not a measured net, it is the absence of a window. Both now say "none"."""
    rows = [_desk(DAY, 10, pnl=30.0, rid=1, mirror=True), _desk(DAY, 12, pnl=-8.0, rid=2, mirror=True)]
    cell = rec.practice_cell(_practice(rows))
    assert "+$0.00" not in cell and "n=0" not in cell and cell.startswith("what-if: none (no plain window); mirror"), cell
    md = rec.render_markdown(_day_record(rows))
    today = md[md.index("### `signal_desk`"):]
    assert "what-if: no plain window" in today and "what-if n=0" not in today, today[:600]
    assert "mirror (the opposite bet; not the desk's trade) n=2, 1 right, net +$22.00" in today
    # a plain stream with windows keeps its numbers, and a plain loss of exactly zero dollars is a number, not "none"
    flat = rec.practice_cell(_practice([_desk(DAY, 10, pnl=0.0, rid=1)]))
    assert flat.startswith("what-if n=1 w0 +$0.00") or flat.startswith("what-if n=1 w0 -$0.00"), flat


def test_the_week_line_and_the_json_n_disagreed_with_the_cell():
    """The review of 24 Nov, F13 finding 2: on 23 Nov the cell said plain n=3 and mirror n=4, and the week line and the JSON said n=5, the
    union's count, beside a net that is the plain stream's. Each ``n`` now says which stream it counts."""
    rows = []
    for i, hour in enumerate((10, 12, 14)):
        rows.append(_desk(DAY, hour, pnl=-10.0 - i, rid=10 + i))
    for i, hour in enumerate((9, 11, 13, 15)):
        rows.append(_desk(DAY, hour, pnl=20.0 + i, rid=20 + i, mirror=True))
    p = _practice(rows)
    assert (p.what_if_n, p.mirror_n, p.pooled_n) == (3, 4, 7), "the premise: three different counts of one day"
    cell = rec.practice_cell(p)
    assert "what-if n=3 " in cell and "n=4 " in cell
    words = rec.practice_count_words(p)
    assert words == "n=7 windows of both streams (plain 3, mirror 4)", words
    script = _script()
    lines = script._week_lines(dt.date(2026, 11, 20), {("signal_desk", dt.date(2026, 11, 20)): p, ("opening_drive", dt.date(2026, 11, 20)):
                                                       _practice_of("opening_drive")}, [], {})
    desk_line = next(line for line in lines if line.startswith("`signal_desk`"))
    assert "n=7 windows of both streams (plain 3, mirror 4)" in desk_line, desk_line
    drive_line = next(line for line in lines if line.startswith("`opening_drive`"))
    assert drive_line.endswith("none n=0") or "n=0" in drive_line, drive_line
    js = rec.record_json(_day_record(rows))["strategies"][0]
    item = next(w for w in js["window"] if w["day"] == DAY.isoformat())
    assert (item["plain_n"], item["mirror"]["n"], item["pooled_n"], item["n"]) == (3, 4, 7, 7)
    assert item["n_counts"] == "windows of both streams (plain and mirror): the first verdict's count" and item["net_counts"] == "the plain stream"
    other = rec.record_json(_day_record(rows))["strategies"][0]
    assert other["strategy"] == "signal_desk"


def _practice_of(strategy):
    return rr.window_practice([], [DAY])[(strategy, DAY)]


def _script():
    import importlib.util
    spec = importlib.util.spec_from_file_location("daily_rule_review_f13", pathlib.Path(__file__).resolve().parents[1] / "scripts"
                                                  / "daily_rule_review.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_day_with_no_desk_row_drew_a_mirror_part():
    """No rows: "no trade". A plain-only day: no mirror part in the cell."""
    p = _practice([_desk(DAY, 10, pnl=-3.0, rid=1)])
    assert rec.practice_cell(p) == "what-if n=1 w0 -$3.00" and rec._mirror_json(p)["n"] == 0
    assert rec.practice_cell(_practice([])) == "no trade"


def _old_practice_counts(history, days, windows=()):
    """The window_practice of before F13, for counts only: the desk's plain and mirror rows swept into ONE set of windows."""
    out = {}
    for day in days:
        samples = er.strategy_samples(history, day, windows, None)
        desk_rows = [r for r in history if r.market_date == day and r.signal in er.DESK_BELOW_BAR_SIGNALS]
        kept = er.drop_degraded(desk_rows, windows)
        desk_n = len(er.independent_rows([r for r in kept if er.is_graded(r)]))
        for strategy, s in samples.items():
            what_if = s.what_if_n + (desk_n if strategy == "signal_desk" else 0)
            n = s.n if s.n > 0 else (what_if if strategy in rr.WHAT_IF_COUNTS_FOR else 0)
            label = "own" if s.n > 0 else ("what-if" if strategy in rr.WHAT_IF_COUNTS_FOR and what_if > 0 else "none")
            out[(strategy, day)] = (n, n > 0, label)
    return out


def test_the_first_verdict_changed_when_the_desk_figures_were_split():
    """The always-run shape of 20 Nov: ``n``, ``traded`` and ``label`` of every strategy equal the old ones, whatever the order."""
    history = [*_twentieth(),
               prediction(at=at(DAY, 10, 30), rid=40, signal="opening_drive_confidence_refused", risk_allowed=False, pnl=12.0),
               prediction(at=at(DAY, 11, 30), rid=41, signal="opening_drive", risk_allowed=True, pnl=-6.0)]
    old = _old_practice_counts(history, [DAY])
    for order in (history, list(reversed(history))):
        new = rr.window_practice(order, [DAY])
        assert {k: (v.n, v.traded, v.label) for k, v in new.items()} == old


LEDGER_COPY = os.environ.get("TBOT_F13_LEDGER_COPY") or (
    "/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/"
    "bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/research-day-1123/tbot-copy.sqlite3")


@pytest.mark.skipif(not os.path.exists(LEDGER_COPY), reason="the read-only ledger copy is not on this machine")
def test_the_first_verdict_moved_on_the_real_ledger():
    """The data test: on every day of the real ledger copy, ``n``, ``traded`` and ``label`` of every strategy are what the old
    pooled code gave. Opened ``mode=ro`` with ``query_only``; nothing is written."""
    conn = sqlite3.connect(f"file:{LEDGER_COPY}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        history = load_shadow_predictions(conn)
    finally:
        conn.close()
    days = sorted({r.market_date for r in history})[-12:]
    old = _old_practice_counts(history, days)
    new = rr.window_practice(history, days)
    moved = {k: (old[k], (v.n, v.traded, v.label)) for k, v in new.items() if (v.n, v.traded, v.label) != old[k]}
    assert moved == {}, moved
    desk_days = [d for d in days if any(r.market_date == d and r.signal in er.DESK_BELOW_BAR_SIGNALS for r in history)]
    assert desk_days, "the copy holds no desk row: the check proved nothing"
    # and the desk's figures are order-free on the real rows
    shuffled = history[:]
    random.Random(7).shuffle(shuffled)
    again = rr.window_practice(shuffled, days)
    assert {k: _fields(v) for k, v in again.items() if k[0] == "signal_desk"} == {
        k: _fields(v) for k, v in new.items() if k[0] == "signal_desk"}


# ------------------------------------------------------------------------------------------------ the day file
def _day_record(rows):
    practice = rr.window_practice(rows, WINDOW)
    lock = rr.profit_lock(practice, "signal_desk", WINDOW)
    desk = rec.StrategyDay("signal_desk", practice[("signal_desk", DAY)], (), rr.NoStep("signal_desk", "keep"), None,
                           rec.default_window(practice, "signal_desk", WINDOW), lock, lock.sample)
    return rec.DayRecord(day=DAY, generated_at=at(DAY, 17, 20), finality=rr.Finality(True, ()), quality_text="q",
                         sessions=tuple(WINDOW), strategies=(desk,), ledger=(), verdicts={})


def test_the_disagreement_paragraph_read_the_pooled_desk():
    """The plain rows won on each of three sessions and the mirror rows lost more. The old section 1 pooled them (the sweep kept
    the mirror: a loss), section 1b (money, plain rows only) read a win, and the paragraph said the two sections disagreed. The
    table no longer pools, so there is nothing to disagree about."""
    rows = []
    for i, day in enumerate(WINDOW[-3:]):
        rows.append(_desk(day, 10, pnl=10.0, rid=20 + i))
        rows.append(_desk(day, 10, pnl=-30.0, rid=10 + i, mirror=True))
    md = rec.render_markdown(_day_record(list(reversed(rows))))
    assert "Sections 1 and 1b disagree" not in md, md[md.index("## 1. "):md.index("## 1b.")]
    assert "w1 +$10.00" in md and "n=1 w0 -$30.00" in md


def test_the_day_json_lost_a_window_key():
    """The JSON change is additive: every key of a ``window[]`` item and of ``money`` is still there, plus ``mirror`` and ``pooled_n``."""
    js = rec.record_json(_day_record(_twentieth()))
    entry = js["strategies"][0]
    item = next(w for w in entry["window"] if w["day"] == DAY.isoformat())
    for key in ("day", "label", "n", "net", "money"):
        assert key in item, key
    assert item["mirror"] == {"n": 4, "wins": 4, "net": 526.0, "what": "the opposite bet; not the desk's trade"}
    assert item["pooled_n"] == 4 and item["n"] == 4 and item["net"] == pytest.approx(-166.0)
    assert entry["mirror_today"]["n"] == 4
    for key in ("own_n", "own_wins", "own_net", "what_if_n", "what_if_wins", "what_if_net", "mirror_n", "mirror_net",
                "old_window_n", "old_window_rows", "experiment_rows", "own_raw_n", "own_raw_net", "what_if_raw_n", "what_if_raw_net"):
        assert key in item["money"], key
    assert item["money"]["mirror_wins"] == 4
    other = js["strategies"][0]
    assert "ten_sessions" in other["money"]


def test_the_money_sample_moved_with_the_new_sweep():
    """``DayMoney`` is what it was: the plain rows only, whatever the order, and the mirror apart."""
    rows = _twentieth()
    a = rr.day_money(rows, "signal_desk", DAY)
    b = rr.day_money(list(reversed(rows)), "signal_desk", DAY)
    assert a == b
    assert (a.what_if_n, a.what_if_wins, a.what_if_net, a.mirror_n, a.mirror_net) == (4, 0, -166.0, 4, 526.0)
    assert a.what_if_raw_n == 4 and a.what_if_raw_net == -166.0


def test_the_trade_book_listed_a_mirror_row():
    """The trade book still counts the mirror rows and does not list them; the plain windows are listed in total order."""
    from tbot.research import trade_book as tb
    rows = _twentieth()
    out = tb.build_cards(DAY, trips=None, postmortems=[], lot_paths=None, rows=rows, features=None, macd_bars=[], desk_readings=None,
                         long_term_features=[], settings={"learning_act_threshold": 0.33}, windows=())
    assert out.counts["mirror_rows_not_listed"] == 4
    assert [c.signal for c in out.cards] == [PLAIN] * 4
    again = tb.build_cards(DAY, trips=None, postmortems=[], lot_paths=None, rows=list(reversed(rows)), features=None, macd_bars=[],
                           desk_readings=None, long_term_features=[], settings={"learning_act_threshold": 0.33}, windows=())
    assert [(c.entered_at, c.signal) for c in again.cards] == [(c.entered_at, c.signal) for c in out.cards]


def test_the_review_stepped_a_strategy_on_a_figure_that_depended_on_row_order():
    """Rule 6 and the verdicts read the money sample (plain rows) and are unchanged; ``decide`` on a desk whose pooled figure
    flipped with the input order gives the same answer in both orders."""
    rows = _twentieth()
    answers = set()
    for order in (rows, list(reversed(rows))):
        practice = rr.window_practice(order, WINDOW)
        answers.add((rr.profit_lock(practice, "signal_desk", WINDOW).locked,
                     tuple(rr.losing_streak(practice, "signal_desk", WINDOW))))
    assert len(answers) == 1, answers


def test_the_sweep_kept_a_row_graded_by_the_old_window():
    """The cut of rows graded by the old window still comes before the sweep, and now in the total order."""
    early = dataclasses.replace(_desk(DAY, 10, pnl=50.0, rid=1), exit_at=at(DAY, 10, 45))
    assert early.graded_before_hold_ended
    late = _desk(DAY, 12, pnl=-20.0, rid=2)
    p = _practice([early, late])
    assert (p.money.what_if_n, p.money.what_if_net) == (1, -20.0) and p.money.old_window_rows == 1


def test_the_desk_cell_split_its_row_of_the_section_one_table():
    """A desk cell with a mirror stream holds no pipe: inside the markdown table of section 1 a pipe ends the cell, so the row had 12
    to 14 cells against a header of 11 and a rendered table showed 19 Nov's mirror under 20 Nov (the verifier of 24 Nov, F13-S1)."""
    rows = [_desk(DAY, 10, pnl=-40.0, rid=1), _desk(DAY, 12, pnl=-30.0, rid=2),
            _desk(DAY, 10, pnl=40.0, rid=3, mirror=True), _desk(DAY, 12, pnl=30.0, rid=4, mirror=True)]
    p = _practice(rows)
    cell = rec.practice_cell(p)
    assert "mirror" in cell and "|" not in cell, cell
    header = "| Strategy | 19 Nov | 20 Nov |"
    row = "| `signal_desk` | " + " | ".join([cell, cell]) + " |"
    assert row.count("|") == header.count("|"), (row, header)
