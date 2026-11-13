"""The reasoning each strategy wrote down at the instant it decided reaches the page.

STRATEGY-DATA-MAXIMAL-CAPTURE (13 Nov 2026) added free-text `why` fields to all four live
strategies' decision rows -- opening_drive's `od_why`, macd_rsi's `mr_reason`, signal_desk's
own `why` (and long_term's, which reads opening_drive's `od_why` out of its own order's
`why_bought['drive']`) -- plus their freshness flags, and signal_desk's first ever readout.
A field stored and never drawn is not a feature (CLAUDE.md, working practice): the reflection
log, the calibrator and GEX provenance all passed their tests while nothing read them. So
these run the page's own `featureReadoutHtml`/`strategyBoxHtml`, out of the served script, in
node, and assert on the markup they draw -- never on a substring of the page source.
"""
from __future__ import annotations

from tests.page_harness import js, run_page

# Each fixture is the shape `/api/strategy_boxes` serves on a trade entry's `features`.
OD = {"od_move": 0.0123, "od_rsi": 61.5, "od_why": "up 1.2% from the open, chart agrees",
      "od_bar_age_s": 42.7, "od_in_window": 1, "od_quote_age_s": 3.21,
      "od_underlying_age_s": None, "volume": 1200, "open_interest": None}
MR = {"mr_rsi": 28.4, "mr_hist": -0.0123, "mr_reason": "RSI 28 under 30, histogram turned up",
      "mr_bar_ts": "2026-11-12T10:35:00-05:00", "mr_closes_at": "2026-11-12T10:40:00-05:00",
      "mr_age_s": 12.0, "mr_holes": 0, "mr_in_window": 0,
      "mr_slot_ts": "2026-11-12T10:40:00-05:00"}
# long_term's readout is `_od_readout_from_drive`: the od_* keys, the two order ages always None.
LT = {"od_move": 0.02, "od_why": "+2.00% from the 400.00 open clears the bar",
      "od_bar_age_s": 30.0, "od_in_window": 1, "od_quote_age_s": None,
      "od_underlying_age_s": None, "volume": None, "open_interest": None}
SD = {"direction": "up", "confidence": 0.62,
      "why": "chart rising; above the gamma flip",
      "reasons": ["chart rising", "above the gamma flip"], "blockers": ["spread wide"],
      "carried_by": "chart", "chart_rsi": 57.25, "chart_macd_line": 0.42,
      "chart_macd_signal": 0.31, "chart_macd_histogram": 0.11, "chart_momentum": "rising",
      "chart_extension": "neutral", "chart_just_crossed": None, "chart_bars_used": 120,
      "gamma_regime": "negative", "gamma_flip": 402.5, "net_gex": -125000000.0,
      "quote_age_s": 1.5, "underlying_age_s": None}


def readout(tmp_path, features) -> str:
    return run_page(f"__out=featureReadoutHtml({js(features)});", tmp_path=tmp_path)


def test_the_opening_drive_why_is_drawn_first_and_labelled(tmp_path):
    html = readout(tmp_path, OD)
    assert html.startswith("<details"), "the readout is no longer a native disclosure"
    assert "why · params</summary>" in html
    assert "why:</span> up 1.2% from the open, chart agrees" in html
    # The why leads the body, ahead of the numbers.
    assert html.index("up 1.2% from the open") < html.index("move 0.012")
    assert "bar age 43 s" in html and "in window yes" in html and "quote age 3.2 s" in html


def test_a_null_freshness_value_is_left_out_never_drawn_as_zero(tmp_path):
    html = readout(tmp_path, OD)
    assert "underlying age" not in html, "a NULL underlying age was drawn"
    assert "open interest" not in html


def test_a_stored_zero_flag_reads_no_not_blank(tmp_path):
    html = readout(tmp_path, MR)
    assert "in window no" in html
    assert "holes 0" in html, "a real zero count was dropped as if unknown"


def test_the_macd_rsi_reason_and_its_bar_times_are_drawn_in_eastern(tmp_path):
    html = readout(tmp_path, MR)
    assert "reason:</span> RSI 28 under 30, histogram turned up" in html
    # tz=Asia/Tokyo in the harness: a time drawn in the viewer's zone would read 00:35.
    assert "bar 10:35 ET" in html and "closes 10:40 ET" in html and "slot 10:40 ET" in html
    assert "bar age 12 s" in html


def test_the_long_term_why_reaches_its_own_readout(tmp_path):
    html = readout(tmp_path, LT)
    assert "why:</span> +2.00% from the 400.00 open clears the bar" in html
    assert "quote age" not in html and "underlying age" not in html


def test_signal_desks_first_readout_draws_its_reading_chart_and_gamma(tmp_path):
    html = readout(tmp_path, SD)
    assert "why:</span> chart rising; above the gamma flip" in html
    assert "blockers:</span> spread wide" in html
    assert "direction up" in html and "carried by chart" in html
    assert "momentum rising" in html and "RSI 57.25" in html
    assert "dealer gamma negative" in html and "net GEX -$125.0M" in html
    assert "quote age 1.5 s" in html
    assert "just crossed" not in html, "a NULL just_crossed was drawn"


def test_a_reasons_list_equal_to_the_why_is_not_repeated_word_for_word(tmp_path):
    html = readout(tmp_path, SD)
    assert "reasons:" not in html


def test_a_reasons_list_that_says_more_than_the_why_is_drawn(tmp_path):
    html = readout(tmp_path, {**SD, "why": "chart rising",
                              "reasons": ["chart rising", "news quiet"]})
    assert "reasons:</span> chart rising; news quiet" in html


def test_a_why_carrying_markup_is_escaped(tmp_path):
    html = readout(tmp_path, {"od_why": "<script>x()</script>", "od_move": 0.01,
                              "blockers": ["<b>x</b>"]})
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<b>x</b>" not in html


def test_a_row_with_only_the_old_numeric_params_reads_exactly_as_before(tmp_path):
    html = readout(tmp_path, {"od_move": 0.0123, "od_rsi": 61.5, "volume": 1200})
    assert html == ('<details style="display:inline"><summary class="muted" '
                    'style="font-size:9.5px;cursor:pointer;display:inline">params</summary>'
                    '<span class="muted" style="font-size:9.5px"> move 0.012 · RSI 61.50 · '
                    'volume 1200</span></details>')


def test_nothing_captured_draws_nothing(tmp_path):
    out = run_page("__out=[featureReadoutHtml(null), featureReadoutHtml({}), "
                   "featureReadoutHtml({od_why:'', reasons:[], blockers:[]})];",
                   tmp_path=tmp_path)
    assert out == ["", "", ""]


def test_an_empty_signal_desk_box_is_a_normal_state_not_an_error(tmp_path):
    """No signal_desk reading has fired since the capture landed (market closed): the box
    must read as quiet, not broken, and must not throw."""
    box = {"potential": None, "open": None, "closed": {"wins": [], "losses": []},
           "all": {"wins": [], "losses": []}, "last_trade_at": None, "trend": None,
           "features_note": None, "tier": "shadow"}
    html = run_page(f"__out=strategyBoxHtml('signal_desk', {js(box)}, null);",
                    tmp_path=tmp_path)
    assert "signal_desk" in html and "none yet" in html
    assert "warn" not in html and "did not answer" not in html


def test_a_signal_desk_trade_carries_its_readout_into_the_trade_list(tmp_path):
    entry = {"occ_symbol": "TSLA261120C00400000", "opened_at": "2026-11-13T15:00:00+00:00",
             "closed_at": "2026-11-13T16:00:00+00:00", "pnl_dollars": 12.0, "won": True,
             "features": SD}
    box = {"potential": None, "open": None, "closed": {"wins": [entry], "losses": []},
           "all": {"wins": [entry], "losses": []}, "last_trade_at": entry["closed_at"],
           "trend": None, "features_note": None, "tier": "shadow"}
    html = run_page(f"__out=strategyBoxHtml('signal_desk', {js(box)}, null);",
                    tmp_path=tmp_path)
    assert "chart rising; above the gamma flip" in html
    assert "<details" in html


def _served_boxes(tmp_path, *, signal, features=None, desk_row=None) -> dict:
    """`/api/strategy_boxes` as the API serves it, off a real migrated ledger holding one
    graded shadow trade (and, for signal_desk, its own decision-features row)."""
    import datetime as dt

    from fastapi.testclient import TestClient
    from freezegun import freeze_time

    import tbot.web.api as api
    from tbot.market_calendar import ET
    from tbot.storage.db import connect, migrate
    from tbot.storage.shadow import (
        prediction_table_for,
        record_shadow_candidate,
        resolve_prediction,
    )
    from tbot.storage.signal_desk_features import record_signal_desk_decision_features
    from tbot.web.api import DashboardState, create_app

    at = dt.datetime(2026, 11, 13, 10, 0, tzinfo=ET)
    due = at + dt.timedelta(hours=1)
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    try:
        occ = "TSLA261120C00400000"
        record_shadow_candidate(
            conn, cycle_at=at, market_date=at.date(), rank=1, occ_symbol=occ, root="TSLA",
            right="C", strike=400.0, expiry=dt.date(2026, 11, 20), dte=7, entry_price=1.20,
            bid=1.10, ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
            iv=0.5, spot=400.0, spot_source="t", signal=signal, confidence=0.55,
            hold_hours=1.0, risk_allowed=True, refusing_rule=None, quantity=1,
            resolve_after=due, features=features)
        table = prediction_table_for(signal)
        row = conn.execute(f"SELECT id FROM {table} WHERE cycle_at = ? AND occ_symbol = ?",
                           (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
        resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.3,
                           exit_source="book", pnl_dollars=10.0, pnl_pct=0.08,
                           resolution="WIN", table=table)
        if desk_row is not None:
            record_signal_desk_decision_features(conn, cycle_at=at, market_date=at.date(),
                                                 rows=[{"signal_name": signal, **desk_row}])
        client = TestClient(create_app(DashboardState(conn=conn)))
        original = api.read_round_trips
        api.read_round_trips = lambda c: ([], [])
        try:
            with freeze_time(due.astimezone(dt.UTC)):
                return client.get("/api/strategy_boxes").json()
        finally:
            api.read_round_trips = original
    finally:
        conn.close()


def test_an_opening_drive_why_travels_from_the_ledger_to_the_drawn_box(tmp_path):
    body = _served_boxes(tmp_path, signal="opening_drive",
                         features={"od_move": 0.004, "od_why": "move cleared the threshold",
                                   "od_bar_age_s": 12.5, "od_in_window": True})
    html = run_page(f"__out=strategyBoxesHtml({js(body)}, 'shadow', null);", tmp_path=tmp_path)
    assert "why:</span> move cleared the threshold" in html
    assert "bar age 13 s" in html and "in window yes" in html


def test_a_signal_desk_why_travels_from_its_own_table_to_the_drawn_box(tmp_path):
    body = _served_boxes(tmp_path, signal="momentum", desk_row={
        "direction": "up", "confidence": 0.6, "why": "chart rising; news quiet",
        "reasons": ["chart rising", "news quiet"], "blockers": ["spread wide"],
        "carried_by": "chart", "chart_momentum": "rising", "net_gex": -2.5e8})
    assert body["shadow"]["signal_desk"]["features_note"] is None
    html = run_page(f"__out=strategyBoxesHtml({js(body)}, 'shadow', null);", tmp_path=tmp_path)
    assert "why:</span> chart rising; news quiet" in html
    assert "blockers:</span> spread wide" in html and "net GEX -$250.0M" in html
    assert "does not capture" not in html


def test_every_readout_field_the_api_serves_has_a_label_on_the_page(tmp_path):
    """Upstream and downstream in sync (CLAUDE.md, working practice): a key the API adds to
    a trade's `features` with no label here is dropped silently by `featureReadoutHtml`."""
    import tbot.web.api as api

    served = (set(api._OD_FEATURE_FIELDS) | set(api._MR_FEATURE_FIELDS)
              | {"volume", "open_interest"} | set(api._SIGNAL_DESK_FEATURE_FIELDS)
              | set(api._od_readout_from_drive({"move": 0.01})))
    labelled = set(run_page(
        "__out=[...FEATURE_LABELS, ...FEATURE_WHY_LABELS, ...FEATURE_LIST_LABELS, "
        "...FEATURE_GROUPS.flatMap(g=>g[1])].map(p=>p[0]);", tmp_path=tmp_path))
    assert served - labelled == set(), f"served with no label on the page: {served - labelled}"
