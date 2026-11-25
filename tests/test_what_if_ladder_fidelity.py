"""The replay against real lots (the brief's section 2.2), the stream summaries, and the one-hour comparison column.

Real lots are read from the order ledger's fills (read only); a prediction row is matched to the lot it was bought as by
LEARN-3's rule. The sample is small, one regime, one vendor and hindsight: these tests pin the ARITHMETIC of the
comparison, not a finding.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json

import pytest

from tbot.research import what_if_ladder as wl
from tbot.storage.db import connect, migrate
from tests.test_what_if_ladder import LT, SH, T0, fees_for, path, row

UTC = dt.UTC


def _ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _order(conn, *, occ: str, ordered_at: dt.datetime, filled_at: dt.datetime, qty: int, price: float,
           fees: float, reason: str | None, strategy: str | None = "long_term", key: str = "") -> None:
    """One order (seq 0) and its fill, in the shape the engine writes (`meta.strategy`, `meta.reason`)."""
    order_id = f"o-{key}-{ordered_at.isoformat()}-{qty}"
    meta = {k: v for k, v in (("strategy", strategy), ("reason", reason)) if v}
    conn.execute("INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, "
                 "idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
                 (order_id, 0, "filled", json.dumps({"quantity": abs(qty), "meta": meta}), ordered_at.isoformat(),
                  ordered_at.isoformat(), f"k-{order_id}", "webull"))
    row_ = conn.execute("SELECT contract_id FROM option_contract WHERE occ_symbol = ?", (occ,)).fetchone()
    if row_ is None:
        cur = conn.execute("INSERT INTO option_contract (occ_symbol, underlying, expiry, strike, right, multiplier, "
                           "root_symbol, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?)",
                           (occ, "TSLA", "2026-12-18", 400.0, "C", 100, "TSLA", "x", "x"))
        contract_id = cur.lastrowid
    else:
        contract_id = row_[0]
    conn.execute("INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, venue) "
                 "VALUES (?,?,?,?,?,?,?,?)", (order_id, contract_id, qty, price, fees, filled_at.isoformat(),
                                              f"f-{order_id}", "webull"))
    conn.commit()


def _lot(conn, *, occ, entered: dt.datetime, entry_price, exited: dt.datetime, exit_price, reason,
         entry_fees=0.05, exit_fees=0.08, qty=1, key="", exit_strategy: str | None = None):
    """An entry and an exit. A rule exit is found by `long_term_fills` through its reason (`long_term_...`); an
    operator's Sell has no such prefix and the live ledger finds it through the post-mortem row, so a test that writes
    no post-mortem tags its order with the strategy instead (`exit_strategy`)."""
    _order(conn, occ=occ, ordered_at=entered, filled_at=entered + dt.timedelta(seconds=14), qty=qty, price=entry_price,
           fees=entry_fees, reason=None, key=key)
    _order(conn, occ=occ, ordered_at=exited, filled_at=exited + dt.timedelta(seconds=10), qty=-qty, price=exit_price,
           fees=exit_fees, reason=reason, strategy=exit_strategy, key=key)


def test_the_real_lots_were_paired_first_in_first_out_and_priced_after_both_fees(tmp_path):
    conn = _ledger(tmp_path)
    occ = "TSLA261218C00400000"
    _lot(conn, occ=occ, entered=T0.astimezone(UTC), entry_price=10.00, exited=(T0 + dt.timedelta(minutes=8)).astimezone(UTC),
         exit_price=7.90, reason="long_term_stop", key="a")
    # another contract, another strategy's order: not a long_term lot
    _lot(conn, occ="TSLA261204P00350000", entered=T0.astimezone(UTC), entry_price=5.0,
         exited=(T0 + dt.timedelta(minutes=9)).astimezone(UTC), exit_price=6.0, reason="target", key="b")
    conn.execute("UPDATE order_events SET payload_json = json_set(payload_json, '$.meta.strategy', 'opening_drive') "
                 "WHERE order_id LIKE 'o-b-%' AND seq = 0")
    conn.commit()
    lots = wl.real_lots(conn, since=dt.date(2026, 11, 19))
    conn.close()
    assert len(lots) == 1, lots
    lot = lots[0]
    assert (lot.occ_symbol, lot.quantity, lot.exit_reason, lot.manual) == (occ, 1, "long_term_stop", False)
    assert lot.net == pytest.approx((7.90 - 10.00) * 100.0 - 0.05 - 0.08)
    assert lot.opened_at == T0.astimezone(UTC)                      # the order's own clock, not the fill's


def test_a_manual_sell_was_counted_as_the_rules_exit(tmp_path):
    conn = _ledger(tmp_path)
    _lot(conn, occ="TSLA261218C00400000", entered=T0.astimezone(UTC), entry_price=10.00,
         exited=(T0 + dt.timedelta(minutes=30)).astimezone(UTC), exit_price=10.10, reason="operator_manual", key="m",
         exit_strategy="long_term")
    [lot] = wl.real_lots(conn, since=dt.date(2026, 11, 19))
    conn.close()
    assert lot.manual is True
    r = row()
    grade = wl.grade_row(r, path(T0, [10.5, 11.0, 11.6, 11.2, 11.9]), schedule=[])
    f = wl.fidelity([(lot, r, grade)])
    assert f.manual == 1 and f.lots == 0 and f.mean_abs_error is None, "a hand sale entered the rule's fidelity"


def test_a_prediction_row_was_matched_to_the_wrong_lot(tmp_path):
    conn = _ledger(tmp_path)
    occ = "TSLA261218C00400000"
    _lot(conn, occ=occ, entered=T0.astimezone(UTC), entry_price=10.0, exited=(T0 + dt.timedelta(minutes=8)).astimezone(UTC),
         exit_price=7.9, reason="long_term_stop", key="a")
    [lot] = wl.real_lots(conn, since=dt.date(2026, 11, 19))
    conn.close()
    exact = row(at=T0, pid=1)
    near = row(at=T0 + dt.timedelta(seconds=1.5), pid=2)
    far = row(at=T0 + dt.timedelta(seconds=5), pid=3)
    other = row(at=T0, pid=4, occ="TSLA261218C00410000")
    pairs = wl.match_lots([lot], [far, near, other, exact])
    assert [(p.id) for _l, p in pairs] == [1], "the nearest row of the same contract within 2 s, one row to one lot"
    assert wl.match_lots([lot], [far, other]) == []
    two = wl.match_lots([lot, dataclasses.replace(lot, opened_at=lot.opened_at + dt.timedelta(seconds=1))], [exact])
    assert len(two) == 1, "one row was the entry of two lots"


def test_the_entry_match_tolerance_equals_the_ledgers():
    from tbot.learning.tier_promotion import ENTRY_MATCH_TOLERANCE_S

    assert wl.ENTRY_MATCH_TOLERANCE_S == ENTRY_MATCH_TOLERANCE_S


def test_the_fidelity_counted_a_lot_the_ladder_could_not_grade_as_a_zero_error(tmp_path):
    conn = _ledger(tmp_path)
    occ = "TSLA261218C00400000"
    _lot(conn, occ=occ, entered=T0.astimezone(UTC), entry_price=10.0, exited=(T0 + dt.timedelta(minutes=8)).astimezone(UTC),
         exit_price=7.9, reason="long_term_stop", key="a")
    [lot] = wl.real_lots(conn, since=dt.date(2026, 11, 19))
    conn.close()
    r = row()
    unknown = wl.grade_row(r, [], schedule=[])
    f = wl.fidelity([(lot, r, unknown)])
    assert f.ungraded == 1 and f.lots == 0 and f.mean_abs_error is None and f.median_abs_error is None


def test_the_fidelity_compared_the_ladder_and_the_one_hour_grade_on_the_same_lots(tmp_path):
    """Two lots: the stop (real -$210.13) and a target. The ladder lands on the real net; the one-hour mark (9.80 for the
    first) says -$20: the comparison column. One lot has no one-hour grade (row 2825's shape) and leaves that block."""
    conn = _ledger(tmp_path)
    a, b = "TSLA261218C00400000", "TSLA261218C00410000"
    _lot(conn, occ=a, entered=T0.astimezone(UTC), entry_price=10.00,
         exited=(T0 + dt.timedelta(minutes=7)).astimezone(UTC), exit_price=7.90, reason="long_term_stop", key="a")
    t1 = T0 + dt.timedelta(hours=2)
    _lot(conn, occ=b, entered=t1.astimezone(UTC), entry_price=10.00,
         exited=(t1 + dt.timedelta(minutes=3)).astimezone(UTC), exit_price=11.60, reason="long_term_target", key="b")
    lots = wl.real_lots(conn, since=dt.date(2026, 11, 19))
    conn.close()
    r1 = row(at=T0, pid=1, occ=a, exit_price=9.80)
    r2 = row(at=t1, pid=2, occ=b, resolution="UNKNOWN", exit_price=None)
    g1 = wl.grade_row(r1, path(T0, [9.9, 9.8, 9.6, 9.3, 9.0, 8.5, 7.95, 7.90, 8.6]), schedule=[])
    g2 = wl.grade_row(r2, path(t1, [10.6, 11.6, 11.6, 11.7]), schedule=[])
    by_occ = {lot.occ_symbol: lot for lot in lots}
    f = wl.fidelity([(by_occ[a], r1, g1), (by_occ[b], r2, g2)])
    assert f.lots == 2 and f.manual == 0 and f.ungraded == 0
    assert f.within == 2 and f.same_sign == 2 and f.same_reason == 2
    assert f.mean_abs_error < 1.0
    assert f.with_one_hour == 1, "a lot with no one-hour grade is in the one-hour block"
    assert f.one_hour_within == 0 and f.one_hour_same_sign == 1 and f.one_hour_mean_abs_error > 180.0
    assert f.ladder_within_same_lots == 1 and f.ladder_mean_abs_error_same_lots < 1.0
    assert f.sum_real == pytest.approx(sum(lot.net for lot in lots))


def test_a_stream_was_summed_with_another(tmp_path):
    """One summary per stream: the desk's plain rows and its mirror (the OPPOSITE bet) are two streams, the drive's what-if
    rows a third, `long_term` a fourth, and their money is never added. The kind of a stream is the review's own
    (`eod_review.kind_of_row`): every `long_term_prediction` row is a what-if row there."""
    pairs = []
    spec = [(LT, "long_term", True), (SH, "mean_reversion_below_bar", False),
            (SH, "mean_reversion_inverted_below_bar", False), (SH, "opening_drive_confidence_refused", False)]
    for k, (table, signal, allowed) in enumerate(spec):
        r = row(table=table, signal=signal, pid=k + 1, entry=1.00 if table == SH else 10.00, risk_allowed=allowed,
                occ=f"TSLA261218C004{k}0000")
        bids = [1.05, 1.13, 1.10, 1.0] if table == SH else [10.6, 11.6, 11.2, 11.9]
        g = wl.grade_row(r, path(T0, bids, spread=0.04 if table == SH else 0.30), schedule=[])
        pairs.append((r, g))
    summaries = wl.summarise_streams(pairs)
    assert [(s.table, s.signal, s.kind) for s in summaries] == [
        (LT, "long_term", "what_if"), (SH, "mean_reversion_below_bar", "what_if"),
        (SH, "mean_reversion_inverted_below_bar", "mirror"), (SH, "opening_drive_confidence_refused", "what_if")]
    assert all(s.rows == 1 for s in summaries)
    plain = next(s for s in summaries if s.signal == "mean_reversion_below_bar")
    assert plain.ladder_net == pytest.approx((1.10 - 1.00) * 100.0 - fees_for(dt.date(2026, 11, 20), 1, 1.10))
    assert plain.one_hour_graded == 1 and plain.windows_ladder == 1 and plain.windows_one_hour == 1
    assert plain.complete_ladder is False


def test_the_summary_left_a_what_if_row_with_no_sale_out_of_the_money():
    r = row()
    unknown = wl.grade_row(r, [], schedule=[])
    [s] = wl.summarise_streams([(r, unknown)])
    assert (s.rows, s.ladder_graded, s.unknown, s.ladder_net, s.ladder_wins) == (1, 0, 1, 0.0, 0)
    assert s.unknown_whys and "no quote" in s.unknown_whys[0][0]


def test_the_report_said_nothing_about_a_partial_ladder():
    r = row(table=SH, entry=1.00, pid=3, exit_price=1.02)
    g = wl.grade_row(r, path(T0, [1.05, 1.13, 1.10, 1.0], spread=0.04), schedule=[])
    text = "\n".join(wl.stream_lines(wl.summarise_streams([(r, g)])))
    assert "PARTIAL" in text and "give-back" in text and "wl0" in text and wl.GRADER_VERSION in text and "hindsight" in text


def test_the_fidelity_lines_gave_a_percentage_for_eighteen_lots():
    f = wl.Fidelity(lots=18, manual=3, ungraded=0, mean_abs_error=8.3, median_abs_error=5.0, max_abs_error=50.0, within=16,
                    same_sign=18, same_reason=18, sum_real=-427.4, sum_ladder=-337.4, with_one_hour=18,
                    one_hour_mean_abs_error=59.4, one_hour_within=5, one_hour_same_sign=15,
                    ladder_mean_abs_error_same_lots=8.3, ladder_within_same_lots=16, ladder_same_sign_same_lots=18)
    text = "\n".join(wl.fidelity_lines(f))
    assert "16 of 18" in text and "5 of 18" in text and "hindsight" in text and "3" in text
    assert "%" not in text, "18 lots do not support a percentage"


# ----------------------------------------------------------------- the streams (the review's S1, S2 and S3, 25 Nov 2026)
def _graded(rows, bids, **kw):
    return [(r, wl.grade_row(r, path(T0, bids, **kw), schedule=[])) for r in rows]


def test_a_stream_pooled_the_allowed_and_the_refused_rows_of_one_signal():
    """`--include-refused-long-term` grades the 51 allowed rows of 19 to 24 Nov together with about 1,000 rows the risk rules
    refused, all `long_term` in the same table. One line held both (1,108 rows, labelled "own"): own and what-if rows
    added. The stream key holds `risk_allowed` and the kind."""
    allowed = row(pid=1, risk_allowed=True)
    refused = row(pid=2, risk_allowed=False, occ="TSLA261218C00410000")
    pairs = _graded([allowed, refused], [10.6, 11.6, 11.2, 11.9])
    summaries = wl.summarise_streams(pairs)
    assert len(summaries) == 2, [(s.signal, s.rows) for s in summaries]
    assert [(s.signal, s.risk_allowed, s.rows) for s in summaries] == [("long_term", False, 1), ("long_term", True, 1)]
    text = "\n".join(wl.stream_lines(summaries))
    assert "risk_allowed true" in text and "risk_allowed false" in text


def test_the_stream_kind_contradicted_the_reviews_kind_of_row():
    """`stream_kind` is the review's `kind_of_row` (one definition) plus the desk's mirror, found by name as the review's
    own readers find it. The grader called an allowed `long_term` row "own" where the review calls every
    `long_term_prediction` row a what-if."""
    import ast
    import inspect

    from tbot.research import eod_review as er

    cases = [row(pid=1), row(pid=2, risk_allowed=False), row(table=SH, signal="macd_rsi", pid=3, risk_allowed=True, entry=1.0),
             row(table=SH, pid=4, risk_allowed=False, entry=1.0),
             row(table=SH, signal="opening_drive_arm_N0", pid=5, risk_allowed=True, entry=1.0)]
    for r in cases:
        assert wl.stream_kind(r) == er.kind_of_row(r), (r.table, r.signal, r.risk_allowed)
    assert wl.stream_kind(row()) == "what_if"
    assert wl.stream_kind(cases[2]) == "shadow"
    mirror = row(table=SH, signal="mean_reversion_inverted_below_bar", risk_allowed=False, pid=6, entry=1.0)
    assert wl.stream_kind(mirror) == "mirror"
    names = {n.id for n in ast.walk(ast.parse(inspect.getsource(wl.stream_kind))) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(ast.parse(inspect.getsource(wl.stream_kind))) if isinstance(n, ast.Attribute)}
    names |= {a.name for n in ast.walk(ast.parse(inspect.getsource(wl.stream_kind))) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert "kind_of_row" in names, "stream_kind has its own copy of the review's kind: use the review's"


def _ledger_with_orders(tmp_path):
    """A ledger with four contracts: A has a filled long_term entry (and its exit), B no order at all, C an order that never
    filled, D a filled entry of ANOTHER strategy's order."""
    conn = _ledger(tmp_path)
    a, b, c, d = (f"TSLA261218C004{k}0000" for k in range(4))
    _lot(conn, occ=a, entered=T0.astimezone(UTC), entry_price=10.00, exited=(T0 + dt.timedelta(minutes=8)).astimezone(UTC),
         exit_price=7.90, reason="long_term_stop", key="a")
    conn.execute("INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, recorded_at, idempotency_key, "
                 "venue) VALUES (?,?,?,?,?,?,?,?)",
                 ("o-c", 0, "cancelled", json.dumps({"quantity": 1, "meta": {"strategy": "long_term"}}),
                  T0.astimezone(UTC).isoformat(), T0.astimezone(UTC).isoformat(), "k-o-c", "webull"))
    _order(conn, occ=d, ordered_at=T0.astimezone(UTC), filled_at=T0.astimezone(UTC) + dt.timedelta(seconds=9), qty=1, price=5.0,
           fees=0.05, reason=None, strategy="opening_drive", key="d")
    conn.commit()
    return conn, a, b, c, d


def test_the_filled_entry_rows_disagreed_with_learn_3(tmp_path):
    """"N of M rows had a filled entry order" is LEARN-3's own count: an order of the strategy with an entry fill, matched to
    the row by the same contract within 2 s of its clock, the nearest first, one order to one row. The two are held equal on
    one ledger: the same rows, the same answer. (An order of another strategy, an order that never filled and a contract with
    no order are not entries; two rows 1.5 s apart are one entry.)"""
    from tbot.learning import tier_promotion

    conn, a, b, c, d = _ledger_with_orders(tmp_path)
    rows = [row(pid=1, occ=a), row(pid=2, occ=b), row(pid=3, occ=c), row(pid=4, occ=d),
            row(pid=5, occ=a, at=T0 + dt.timedelta(seconds=1.5))]
    keys = wl.filled_entry_keys(conn, rows)
    kept, unfilled = tier_promotion._split_by_filled_entry(conn, "long_term", rows)
    conn.close()
    assert keys == {(LT, r.id) for r in kept} == {(LT, 1)}, (keys, [r.id for r in kept])
    assert {r.id for r in unfilled} == {2, 3, 4, 5}


def test_a_long_term_stream_said_nothing_of_the_rows_no_order_followed():
    """The line of a `long_term` stream says how many of its rows had a filled entry order (LEARN-3), where the headline
    figure held rows no order followed (26 of the 51 of 19 to 24 Nov). Not read is unknown, never zero; a shadow stream has no
    entry order and says nothing of one."""
    rows = [row(pid=k, occ=f"TSLA261218C004{k}0000") for k in range(1, 5)]
    pairs = _graded(rows, [10.6, 11.6, 11.2, 11.9])
    [s] = wl.summarise_streams(pairs, filled_entry_keys={(LT, 1), (LT, 2)})
    assert (s.rows, s.stands_for_an_order, s.filled_entries) == (4, True, 2)
    assert "2 of 4 rows had a filled entry order (LEARN-3)" in "\n".join(wl.stream_lines([s]))
    [unread] = wl.summarise_streams(pairs)
    assert unread.filled_entries is None
    text = "\n".join(wl.stream_lines([unread]))
    assert "filled entry order" in text and "unknown" in text and "0 of 4" not in text
    shadow = row(table=SH, entry=1.00, pid=3)
    [sh] = wl.summarise_streams(_graded([shadow], [1.05, 1.13, 1.10, 1.0], spread=0.04), filled_entry_keys=set())
    assert sh.stands_for_an_order is False and "filled entry" not in "\n".join(wl.stream_lines([sh]))


def test_a_stream_said_nothing_of_the_entries_struck_on_a_stale_quote():
    """24 of the 51 allowed `long_term` rows entered on a quote older than 30 s or of unknown age. The line counts them over
    the rows that carry money."""
    fresh = _graded([row(pid=1)], [10.6, 11.6, 11.2, 11.9], entry_age=3.0)
    stale = _graded([row(pid=2, occ="TSLA261218C00410000")], [10.6, 11.6, 11.2, 11.9], entry_age=125.0)
    unaged = _graded([row(pid=3, occ="TSLA261218C00420000")], [10.6, 11.6, 11.2, 11.9], entry_age=None)
    [s] = wl.summarise_streams([*fresh, *stale, *unaged])
    assert s.entry_stale == 2 and s.ladder_graded == 3
    assert "entry quote older than 30 s or of unknown age on 2 of the 3 graded rows" in "\n".join(wl.stream_lines([s]))


def test_the_partial_label_hid_the_trend_hold_and_the_strategys_own_exit():
    """The shared ladder replayed here has no give-back, chart-trend or trail rung, AND no trend hold: the engine passes the
    trend to `should_exit`, so a lot the trend favours is held from 1 h up to the 4 h ceiling where the replay always sells at
    1 h (110 of 1,357 shared-ladder rows end on the time rung). A `macd_rsi` row also runs the shared $12 / 4% tier, not the
    strategy's own $30 target (`Engine._rules_for_position`) or its indicator exit. The labels and the summaries say both."""
    drive = row(table=SH, entry=1.00, pid=3)
    macd = row(table=SH, signal="macd_rsi", risk_allowed=True, entry=1.00, pid=4, occ="TSLA261218C00410000")
    lt = row(pid=5, occ="TSLA261218C00420000")
    summaries = wl.summarise_streams(_graded([drive, macd], [1.05, 1.13, 1.10, 1.0], spread=0.04)
                                     + _graded([lt], [10.6, 11.6, 11.2, 11.9]))
    by_signal = {s.signal: s for s in summaries}
    for text_ in ("\n".join(wl.stream_lines([by_signal["opening_drive_confidence_refused"]])),
                  "\n".join(wl.stream_lines([by_signal["macd_rsi"]]))):
        assert "no trend hold" in text_ and "1 h" in text_ and "4 h" in text_, text_
        assert "give-back" in text_ and "PARTIAL" in text_
    drive_text = "\n".join(wl.stream_lines([by_signal["opening_drive_confidence_refused"]]))
    macd_text = "\n".join(wl.stream_lines([by_signal["macd_rsi"]]))
    assert "$30 target" not in drive_text and "indicator exit" not in drive_text
    assert "$30 target" in macd_text and "indicator exit" in macd_text
    lt_text = "\n".join(wl.stream_lines([by_signal["long_term"]]))
    assert "complete ladder" in lt_text and "trend hold" not in lt_text
    assert by_signal["long_term"].omissions == () and len(by_signal["macd_rsi"].omissions) > len(
        by_signal["opening_drive_confidence_refused"].omissions) >= 2


def test_the_net_of_overlapping_rows_was_not_labelled_overlapping():
    """A stream's net is the sum of ALL its rows, and the rows of one stream overlap in time (the drive's 684 rows are 103
    windows): the figure is labelled so, beside the windows line that counts the independent ones."""
    text = "\n".join(wl.stream_lines(wl.summarise_streams(_graded([row(pid=1)], [10.6, 11.6, 11.2, 11.9]))))
    assert "overlapping" in text and "independent windows" in text
    assert text.count("net") >= 2


def test_a_one_hour_win_before_fees_was_counted_a_win():
    """M30. The one-hour column is charged the same fees as the ladder column, so a win is a win AFTER them: a row that
    gained $0.10 before fees and paid $0.14 of them is not one (a sub-tick price, which a real book never prints; the boundary)."""
    r = row(exit_price=10.001, resolution="WIN")
    g = wl.grade_row(r, path(T0, [10.5, 11.0, 11.6, 11.2]), schedule=[])
    [s] = wl.summarise_streams([(r, g)])
    assert r.pnl_dollars > 0 and wl.flat_net(r) < 0
    assert s.one_hour_graded == 1 and s.one_hour_wins == 0
    assert s.one_hour_net == pytest.approx(wl.flat_net(r))


# ---------------------------------------------------- the verifier's surviving mutants (test gaps, 25 Nov 2026)
def test_real_lots_were_paired_last_in_first_out(tmp_path):
    """Two lots of one contract in a row: bought at 10.00 and at 12.00, sold at 9.00 and at 13.00. First in, first out pairs
    10.00 with 9.00 (-$100) and 12.00 with 13.00 (+$100); last in, first out would give -$300 and +$300."""
    conn = _ledger(tmp_path)
    occ = "TSLA261218C00400000"
    t = T0.astimezone(UTC)
    _order(conn, occ=occ, ordered_at=t, filled_at=t + dt.timedelta(seconds=5), qty=1, price=10.00, fees=0.0, reason=None, key="e1")
    _order(conn, occ=occ, ordered_at=t + dt.timedelta(minutes=5), filled_at=t + dt.timedelta(minutes=5, seconds=5), qty=1,
           price=12.00, fees=0.0, reason=None, key="e2")
    _order(conn, occ=occ, ordered_at=t + dt.timedelta(minutes=10), filled_at=t + dt.timedelta(minutes=10, seconds=5), qty=-1,
           price=9.00, fees=0.0, reason="long_term_stop", key="x1")
    _order(conn, occ=occ, ordered_at=t + dt.timedelta(minutes=20), filled_at=t + dt.timedelta(minutes=20, seconds=5), qty=-1,
           price=13.00, fees=0.0, reason="long_term_target", key="x2")
    lots = wl.real_lots(conn, since=dt.date(2026, 11, 19))
    conn.close()
    assert [(lot.entry_price, lot.exit_price) for lot in lots] == [(10.00, 9.00), (12.00, 13.00)]
    assert [round(lot.net, 2) for lot in lots] == [-100.00, 100.00]


def test_a_row_was_matched_to_the_first_lot_within_two_seconds_and_not_the_nearest(tmp_path):
    """The nearest row wins, not the first inside the tolerance: the lot's order clock is T0 + 2.0 s; the row at T0 is 2.0 s
    away (inside the tolerance, and first in time) and the row at T0 + 1.9 s is 0.1 s away."""
    conn = _ledger(tmp_path)
    occ = "TSLA261218C00400000"
    t = (T0 + dt.timedelta(seconds=2.0)).astimezone(UTC)
    _order(conn, occ=occ, ordered_at=t, filled_at=t + dt.timedelta(seconds=5), qty=1, price=10.0, fees=0.0, reason=None, key="a")
    _order(conn, occ=occ, ordered_at=t + dt.timedelta(minutes=8), filled_at=t + dt.timedelta(minutes=8, seconds=5), qty=-1,
           price=7.9, fees=0.0, reason="long_term_stop", key="a")
    [lot] = wl.real_lots(conn, since=dt.date(2026, 11, 19))
    first = row(at=T0, pid=1)
    nearest = row(at=T0 + dt.timedelta(seconds=1.9), pid=2)
    assert [r.id for _l, r in wl.match_lots([lot], [first, nearest])] == [2]
    keys = wl.filled_entry_keys(conn, [first, nearest])
    conn.close()
    assert keys == {(LT, 2)}, "the filled-entry count matched the first row inside 2 s and not the nearest"


def test_the_headline_held_the_rows_no_order_followed():
    """The `long_term` stream of 19 to 24 Nov: 51 rows, 25 of them bought. The 26 that never became a lot carried $3,901 of the
    $4,274 headline. The line prints the subtotal of the rows a lot was bought from beside the whole stream, labelled, and the
    two parts add up to it."""
    rows = [row(pid=k, occ=f"TSLA261218C004{k}0000") for k in range(1, 5)]
    paths = {1: [10.6, 11.6, 11.2, 11.9], 2: [9.9, 9.8, 7.6, 7.5, 7.5], 3: [10.6, 11.6, 11.2, 11.9], 4: [10.6, 11.6, 11.2, 11.9]}
    pairs = [(r, wl.grade_row(r, path(T0, paths[r.id]), schedule=[])) for r in rows]
    [s] = wl.summarise_streams(pairs, filled_entry_keys={(LT, 1), (LT, 2)})
    bought = [g for r, g in pairs if r.id in (1, 2)]
    rest = [g for r, g in pairs if r.id in (3, 4)]
    assert s.filled_ladder_graded == 2 and s.filled_ladder_wins == 1
    assert s.filled_ladder_net == pytest.approx(sum(g.net for g in bought))
    assert s.filled_ladder_net + sum(g.net for g in rest) == pytest.approx(s.ladder_net)
    assert s.filled_one_hour_graded == 2 and s.filled_one_hour_net == pytest.approx(sum(wl.flat_net(r) for r in rows[:2]))
    text = "\n".join(wl.stream_lines([s]))
    assert "the 2 rows with a filled entry order" in text and "net" in text
    [unread] = wl.summarise_streams(pairs)
    assert unread.filled_ladder_net is None and "the 2 rows with a filled entry order" not in "\n".join(wl.stream_lines([unread]))
