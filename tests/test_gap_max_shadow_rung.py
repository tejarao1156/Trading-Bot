"""The practice exit through the live replay: ``evening_arms.replay(lot, extra_rung=)`` and ``gap_max_shadow.evaluate_lot`` (7 Dec 2026). Tests first.

The practice rung is ONE more exit on top of the live ``decide`` (mode ADD): it is asked only when the live exit holds, at the same point, with the same inputs. With no rung
every arm of the evening table is byte for byte what it was, and the arms version does not move.
"""
from __future__ import annotations

import ast
import dataclasses
import pathlib

from tests._gap_max_support import at, gm, lot, path_from, series

ROOT = pathlib.Path(__file__).resolve().parents[1]
ARMS_VERSION_AT_THE_BASE = "wa425bfd0d"
"""``arms_version()`` at ``0b1c048f``, the head this build started from. A change to the evening arms' constants moves it on purpose and moves this pin with it."""


def _sbk(*, peak5=True, peak15=True, peak1=True, sign=1):
    """Series of 1, 5 and 15 minutes for a fill at 10:20. First peaks: k1 confirmed by the bar ending 10:21 (known 10:21:40), k5 by the bar ending 10:25 (known 10:25:40),
    k15 by the bar ending 10:30 (known 10:30:40). ``sign`` -1 gives the mirror (a put's falling histogram)."""
    s1 = [0.0] * 48 + ([1.0, 2.0, 1.5] if peak1 else [1.0, 2.0, 3.0])
    s5 = [0.0] * 8 + ([1.0, 2.0, 1.5, 1.0, 0.5, 0.2] if peak5 else [1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    s15 = [0.0, 1.0, 2.0, 1.5, 1.0] if peak15 else [0.0, 1.0, 2.0, 3.0, 4.0]
    return {1: series(1, [sign * x for x in s1]), 5: series(5, [sign * x for x in s5]), 15: series(15, [sign * x for x in s15])}


def _good(sbk):
    """The order's record of the gate's readings, equal to the series at bar 5 of each timeframe."""
    return {"readings": [{"k": k, "bar_end": sbk[k].point(3).bar_end.isoformat(), "macd_hist": sbk[k].point(3).hist, "rsi": None} for k in (1, 5, 15)]}


# ---------------------------------------------------------------------------- the keyword on the live replay
def test_the_practice_exit_changed_the_live_arms_table():
    """With ``extra_rung=None`` (the default) ``replay`` is exactly what it was, lot after lot, and ``evaluate_lot`` of the arms table never passes a rung."""
    import tbot.research.evening_arms as ea

    lots = [lot(held=path_from(("10:21", "15:45", 8.0))), lot(held=path_from(("10:21", "10:40", 8.0), ("10:41", "15:45", 6.5))),
            lot(held=path_from(("10:21", "10:50", 8.0), ("10:51", "15:45", 9.5)))]
    for x in lots:
        assert ea.replay(x) == ea.replay(x, extra_rung=None)
        assert ea.replay(x, overrides={"long_term_stop_fraction": 0.2}) == ea.replay(x, overrides={"long_term_stop_fraction": 0.2}, extra_rung=None)
    tree = ast.parse((ROOT / "src/tbot/research/evening_arms.py").read_text())
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name in ("evaluate_lot", "build_day", "_modelled_row"):
            for call in ast.walk(fn):
                if isinstance(call, ast.Call):
                    assert not any(kw.arg == "extra_rung" for kw in call.keywords), f"{fn.name} passes a rung: the arms table must stay as it was"


def test_the_practice_exit_moved_the_arms_version():
    """``arms_version()`` hashes constants only. The practice copy adds none to it."""
    import tbot.research.evening_arms as ea

    assert ea.arms_version() == ARMS_VERSION_AT_THE_BASE
    assert gm().gm_version() != ea.arms_version()


def test_the_extra_rung_is_asked_only_when_the_live_exit_holds_and_with_the_points_inputs():
    import tbot.research.evening_arms as ea

    calls = []

    def spy(**kw):
        calls.append(kw)
        return None

    x = lot(held=path_from(("10:21", "10:30", 8.0), ("10:31", "15:45", 9.5)))      # +18.75% at 10:31: the live target sells there
    rep = ea.replay(x, extra_rung=spy)
    assert rep.exit is not None and rep.exit.reason == "long_term_target"
    assert calls and all(set(c) == {"now", "entry_price", "printed_bid", "quote_age_s"} for c in calls)
    assert all(c["entry_price"] == 8.0 for c in calls)
    assert max(c["now"] for c in calls) < at("10:31"), "the rung must not be asked at the point where the live exit already sold"
    assert calls[0]["now"] == at("10:21") and calls[0]["printed_bid"] == 8.0 and calls[0]["quote_age_s"] == 3.0


def test_the_practice_exit_sold_a_lot_the_live_exit_had_already_sold():
    """The rung never overrides a live sale: a lot that reached its target at 10:40 sells there, practice or not; d is zero and the rung did not fire."""
    m = gm()
    x = lot(held=path_from(("10:21", "10:22", 8.0), ("10:23", "15:45", 9.5)))       # +18.75% at 10:23: before the rung's first instant (10:25:40)
    out = m.evaluate_lot(x, _sbk(), None)
    for name in ("GM_5", "GM_ALL"):
        r = out.rungs[name]
        assert r.fired is False
        assert r.d_next == 0.0 and r.d_same == 0.0
        assert r.replay.exit.reason == "long_term_target"


def test_the_practice_exit_fires_before_the_live_exit_and_both_fills_are_priced():
    """GM_5 peaks (fill 10:20) at the bar ending 10:25 (known 10:25:40): the first fresh point at or after it sells; the next fill is the following reading's bid."""
    m = gm()
    x = lot(held=path_from(("10:21", "10:26", 8.0), ("10:27", "10:27", 8.4), ("10:28", "15:45", 8.2)))
    out = m.evaluate_lot(x, _sbk(), None)
    r = out.rungs["GM_5"]
    assert r.fired is True
    assert r.replay.exit.reason == "gm_gap_peak_gm_5"
    assert r.replay.exit.decided_at == at("10:26")
    live = out.live
    assert live.exit.reason == "long_term_session_end"
    # decided at 10:26 (bid 8.0); next fresh reading 10:27 bids 8.4 -> next fill 8.4; same fill 8.0. The live sale is at 15:40 at 8.2 (fees are the lot's own in both)
    assert r.replay.exit.fill_next == 8.4 and r.replay.exit.fill_same == 8.0
    assert round(r.d_next, 2) == round((8.4 - 8.2) * 100, 2)
    assert round(r.d_same, 2) == round((8.0 - 8.2) * 100, 2)


def test_a_restart_inside_the_hold_changed_the_practice_exit():
    """The restarts reset the floor's and the stop's memories; the rung's instants are the bars', so the practice sale is the same instant with or without one."""
    m = gm()
    base = dict(held=path_from(("10:21", "10:26", 8.0), ("10:27", "10:27", 8.4), ("10:28", "15:45", 8.2)))
    a = m.evaluate_lot(lot(**base), _sbk(), None).rungs["GM_5"].replay.exit
    b = m.evaluate_lot(lot(restarts=(at("10:23"),), **base), _sbk(), None).rungs["GM_5"].replay.exit
    assert (a.reason, a.decided_at, a.fill_next) == (b.reason, b.decided_at, b.fill_next)


def test_the_all_timeframes_rung_fires_at_the_latest_peak_and_a_missing_one_means_no_rung():
    m = gm()
    x = lot(held=path_from(("10:21", "10:30", 8.0), ("10:31", "10:31", 8.6), ("10:32", "15:45", 8.5)))
    all_ = m.evaluate_lot(x, _sbk(), None).rungs["GM_ALL"]
    assert all_.instants == (at("10:30:40"),)            # the latest of 10:21:40, 10:25:40 and 10:30:40
    assert all_.fired is True and all_.replay.exit.decided_at == at("10:31")
    none = m.evaluate_lot(x, _sbk(peak15=False), None).rungs["GM_ALL"]
    assert none.fired is False and none.d_next == 0.0 and none.instants == ()


def test_the_practice_lot_changes_nothing_on_the_live_replay():
    """The live side of the pair is ``replay(lot)``: the practice never edits what the evening table prints for LIVE."""
    import tbot.research.evening_arms as ea

    x = lot(held=path_from(("10:21", "10:26", 8.0), ("10:27", "10:27", 8.4), ("10:28", "15:45", 8.2)))
    before = ea.evaluate_lot(x)
    gm().evaluate_lot(x, _sbk(), None)
    assert ea.evaluate_lot(x) == before


# ---------------------------------------------------------------------------- the lot's own state
def test_a_put_lot_reads_the_put_side_through_the_whole_evaluation():
    """A put with a falling histogram peaks; the same series for a call does not. The side is read from the contract."""
    m = gm()
    falling = _sbk(sign=-1)
    held = path_from(("10:21", "10:26", 8.0), ("10:27", "10:27", 8.4), ("10:28", "15:45", 8.2))
    put = m.evaluate_lot(lot(held=held, occ="TSLA261218P00400000"), falling, None)
    call = m.evaluate_lot(lot(held=held, occ="TSLA261218C00400000"), falling, None)
    assert put.side == -1 and put.rungs["GM_5"].fired is True
    assert call.side == 1 and call.rungs["GM_5"].fired is False


def test_a_hand_sold_lot_counted_as_the_rules_exit():
    """A lot he sold by hand is replayed by the rules' exit (the replay ignores his Sell), labelled, and flagged for the 'rules-sold lots alone' condition."""
    m = gm()
    x = lot(held=path_from(("10:21", "15:45", 8.0)), reason="operator_manual")
    sbk = _sbk()
    out = m.evaluate_lot(x, sbk, _good(sbk))
    assert out.lot.hand_sale is True
    pl = m.paired_lots([out], "GM_5")
    assert pl and pl[0].hand_sale is True


def test_a_lot_with_an_incomplete_replay_is_not_judged_and_never_zero():
    m = gm()
    x = lot(held=path_from(("10:21", "11:00", 8.0)))          # the path ends before the same-day sale
    out = m.evaluate_lot(x, _sbk(), None)
    assert out.judged is False and out.left_out_why
    assert m.paired_lots([out], "GM_5") == []


def test_a_lot_whose_parity_failed_or_is_unknown_is_not_judged():
    m = gm()
    sbk = _sbk()
    x = lot(held=path_from(("10:21", "10:26", 8.0), ("10:27", "10:27", 8.4), ("10:28", "15:45", 8.2)))
    good = _good(sbk)
    assert m.evaluate_lot(x, sbk, good).judged is True
    bad = {"readings": [dict(r, macd_hist=(r["macd_hist"] or 0.0) + 1.0) for r in good["readings"]]}
    out = m.evaluate_lot(x, sbk, bad)
    assert out.judged is False and "macd_hist" in out.left_out_why
    none = m.evaluate_lot(x, sbk, None)
    assert none.judged is False and "record" in none.left_out_why


def test_a_day_with_the_bar_book_off_was_judged_as_no_change():
    """No series at all (the bar file has no bar after the fill): the lot is NOT judged. 'No data' must never read as 'the rung did not fire, d = 0'."""
    m = gm()
    x = lot(held=path_from(("10:21", "10:26", 8.0), ("10:27", "10:27", 8.4), ("10:28", "15:45", 8.2)))
    out = m.evaluate_lot(x, {}, None)
    assert out.judged is False and "bar" in out.left_out_why
    out2 = m.evaluate_lot(x, None, None)
    assert out2.judged is False


def test_the_practice_dollars_are_never_added_to_the_real_dollars():
    """The record keeps the lot's real net apart: no field of an outcome is a sum of the two."""
    m = gm()
    x = lot(held=path_from(("10:21", "10:26", 8.0), ("10:27", "10:27", 8.4), ("10:28", "15:45", 8.2)), net=-120.0)
    out = m.evaluate_lot(x, _sbk(), None)
    names = {f.name for f in dataclasses.fields(out.rungs["GM_5"])}
    assert not any("real" in n or "total" in n or "sum" in n for n in names)
    assert out.lot.net == -120.0


def test_an_incomplete_live_replay_alone_blocks_the_judging():
    """The parity record is GOOD here, so only the incomplete live replay (the path ends before the same-day sale) can keep the lot out of the judging."""
    m = gm()
    sbk = _sbk()
    x = lot(held=path_from(("10:21", "11:00", 8.0)))
    out = m.evaluate_lot(x, sbk, _good(sbk))
    assert out.parity is not None and out.parity.ok is True
    assert out.judged is False and "incomplete" in out.left_out_why
    assert m.paired_lots([out], "GM_5") == []
