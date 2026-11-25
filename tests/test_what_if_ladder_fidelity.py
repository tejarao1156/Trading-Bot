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
    """One summary per (table, signal): the desk's plain rows and its mirror (the OPPOSITE bet) are two streams, the
    drive's what-if rows a third, `long_term` a fourth, and their money is never added."""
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
        (LT, "long_term", "own"), (SH, "mean_reversion_below_bar", "what_if"),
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
    assert "PARTIAL" in text and "give-back" in text and "wl0" in text and "wl1" in text and "hindsight" in text


def test_the_fidelity_lines_gave_a_percentage_for_eighteen_lots():
    f = wl.Fidelity(lots=18, manual=3, ungraded=0, mean_abs_error=8.3, median_abs_error=5.0, max_abs_error=50.0, within=16,
                    same_sign=18, same_reason=18, sum_real=-427.4, sum_ladder=-337.4, with_one_hour=18,
                    one_hour_mean_abs_error=59.4, one_hour_within=5, one_hour_same_sign=15,
                    ladder_mean_abs_error_same_lots=8.3, ladder_within_same_lots=16, ladder_same_sign_same_lots=18)
    text = "\n".join(wl.fidelity_lines(f))
    assert "16 of 18" in text and "5 of 18" in text and "hindsight" in text and "3" in text
    assert "%" not in text, "18 lots do not support a percentage"
