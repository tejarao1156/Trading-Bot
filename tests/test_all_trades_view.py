"""The all-trades view (item 17, 18 Nov 2026): every test is named after the mistake it catches.

The operator, 18 Nov 2026, 14:38 ET: "whatever trade it has done, it has to show in the UI. This
my trade, good trades, bad trades". The record held 14 places where a trade or a would-be trade is
written and 4 of them had no reader at all.

`tests/all_trades_support.py` seeds each source through the repository's own writer where there is
one; the view is read on a second, read-only connection, the way the dashboard reads it.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot.learning.shadow import independent_rows
from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import (
    CONFIDENCE_REFUSAL_SIGNAL,
    RICH_LIFTED_SIGNAL,
    graded_by_signal,
    load_shadow_predictions,
)
from tbot.web import trades_view
from tests.all_trades_support import (
    BASE,
    CLOSE,
    bar,
    desk_reading,
    find,
    host_gap,
    occ,
    predict,
    read_only,
    rejection,
    trip,
)

DAY = "2026-11-18"
CFG = {"shadow_confidence_refusal_max_rows_per_day": 100,
       "shadow_rich_lifted_max_rows_per_day": 600, "shadow_arms_max_rows_per_day": 6,
       "macd_rsi_first_signal_min": 5.0, "macd_rsi_last_signal_min": 330.0}


@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    yield conn, path
    conn.close()


def _build(path, trips=(), *, now=CLOSE, days=1, config=CFG):
    ro = read_only(path)
    try:
        return trades_view.build(ro, list(trips) if trips is not None else None, now=now,
                                 days=days, stale_cycles=3, config=config)
    finally:
        ro.close()


def test_a_what_if_trade_was_mixed_into_the_strategy_record(ledger):
    """A counterfactual, a risk-refused own pick and a long_term proposal are what-ifs. Only an
    own pick the risk rules allowed is a shadow trade, and no total spans two kinds."""
    conn, path = ledger
    predict(conn, at=BASE, occ=occ(401), signal="opening_drive")                      # shadow
    predict(conn, at=BASE, occ=occ(402), signal=CONFIDENCE_REFUSAL_SIGNAL,
            risk_allowed=False, rule="CONFIDENCE_BELOW_THRESHOLD")                     # what-if
    predict(conn, at=BASE, occ=occ(403), signal="opening_drive", risk_allowed=False,
            rule="R7")                                                                # what-if
    predict(conn, at=BASE, occ=occ(404), signal="long_term", risk_allowed=False,
            rule="R6;R7")                                                             # long_term what-if
    out = _build(path)
    shadow = find(out, DAY, "opening_drive", "shadow")
    what_if = find(out, DAY, "opening_drive", "what_if")
    assert [r["contract"] for r in shadow["rows"]] == [occ(401)]
    assert sorted(r["contract"] for r in what_if["rows"]) == [occ(402), occ(403)]
    assert sorted(r["gate"] for r in what_if["rows"]) == ["CONFIDENCE_BELOW_THRESHOLD", "R7"]
    assert shadow["counts"]["rows"] == 1 and what_if["counts"]["rows"] == 2
    lt = find(out, DAY, "long_term", "what_if")
    assert [r["contract"] for r in lt["rows"]] == [occ(404)]
    assert "shadow" not in next(s for d in out["days"] for s in d["strategies"]
                                if s["name"] == "long_term")["kinds"], (
        "long_term's own record is the ledger and its what-ifs, never a shadow block")
    for block in (shadow, what_if, lt):
        assert all(r["kind"] in ("shadow", "what_if") for r in block["rows"])
    assert {r["pnl_basis"] for r in shadow["rows"] + what_if["rows"]} == {
        trades_view.PNL_BASIS["shadow"]}


def test_a_refused_own_tag_row_was_counted_as_a_shadow_trade(ledger):
    """`tier_promotion` drops a risk-refused row (finding #10); this view must agree."""
    conn, path = ledger
    predict(conn, at=BASE, occ=occ(401), signal="macd_rsi", risk_allowed=False, rule="R7",
            resolution=None)
    out = _build(path)
    assert find(out, DAY, "macd_rsi", "shadow")["counts"]["rows"] == 0
    what_if = find(out, DAY, "macd_rsi", "what_if")
    assert what_if["counts"]["rows"] == 1 and what_if["rows"][0]["gate"] == "R7"
    assert what_if["rows"][0]["result"] == "open"


def test_an_overlapping_what_if_stream_was_summed_as_that_many_trades(ledger):
    """The drive's confidence refusals wrote 100 rows on 18 Nov: 17 contracts, 4 independent
    trades. The raw sum was -$1,696 against -$90 independent, and the raw sum is never served."""
    conn, path = ledger
    k = 0
    for window in range(4):
        start = BASE + dt.timedelta(minutes=150 * window)
        for i in range(25):
            predict(conn, at=start + dt.timedelta(minutes=i), occ=occ(400 + (k % 17)),
                    signal=CONFIDENCE_REFUSAL_SIGNAL, risk_allowed=False,
                    rule="CONFIDENCE_BELOW_THRESHOLD", resolution="LOSS", pnl=-22.5)
            k += 1
    out = _build(path, now=BASE + dt.timedelta(hours=11))
    c = find(out, DAY, "opening_drive", "what_if")["counts"]
    assert (c["rows"], c["contracts"], c["independent_n"]) == (100, 17, 4)
    assert (c["independent_wins"], c["independent_losses"]) == (0, 4)
    assert c["independent_net"] == -90.0
    assert c["verdict"] == "insufficient" and c["win_rate"] is None, (
        "four independent trades are under the floor of 30: no win rate")
    assert "raw_net" not in json.dumps(out), "the overlapping raw sum must never be on the wire"


def test_independent_counts_are_the_repositorys_own_sweep(ledger):
    """One definition of independent: the view's count equals `independent_rows` over the same
    graded rows, and equals `graded_by_signal`'s `effective_n` for the same day and strategy."""
    conn, path = ledger
    for i in range(12):
        predict(conn, at=BASE + dt.timedelta(minutes=20 * i), occ=occ(410 + i % 3),
                signal="macd_rsi", resolution="WIN" if i % 3 else "LOSS",
                pnl=30.0 if i % 3 else -12.0)
    out = _build(path)
    c = find(out, DAY, "macd_rsi", "shadow")["counts"]
    ro = read_only(path)
    try:
        graded = [r for r in load_shadow_predictions(ro, start=BASE.date(), end=BASE.date())
                  if r.signal == "macd_rsi"]
        expected = independent_rows(graded)
        record = {r.signal: r for r in graded_by_signal(ro, start=BASE.date(),
                                                          end=BASE.date()).by_signal}
    finally:
        ro.close()
    assert c["independent_n"] == len(expected) == record["macd_rsi"].effective_n
    assert c["independent_wins"] == record["macd_rsi"].independent_wins


def test_an_ungraded_row_was_counted_as_a_loss(ledger):
    """An UNKNOWN row (no book near the exit) and an open row are in neither wins nor losses,
    and carry no dollars."""
    conn, path = ledger
    predict(conn, at=BASE, occ=occ(401), signal="macd_rsi", resolution="UNKNOWN")
    predict(conn, at=BASE + dt.timedelta(hours=4), occ=occ(402), signal="macd_rsi",
            resolution=None)
    out = _build(path, now=BASE + dt.timedelta(hours=5))
    block = find(out, DAY, "macd_rsi", "shadow")
    c = block["counts"]
    assert (c["rows"], c["graded"], c["unknown"], c["open"]) == (2, 0, 1, 1)
    assert (c["independent_wins"], c["independent_losses"], c["independent_net"]) == (0, 0, None)
    by_contract = {r["contract"]: r for r in block["rows"]}
    assert by_contract[occ(401)]["result"] == "unknown"
    assert by_contract[occ(401)]["pnl_dollars"] is None
    assert by_contract[occ(402)]["result"] == "open" and by_contract[occ(402)]["due_at"]
    assert by_contract[occ(402)]["pnl_dollars"] is None


def test_a_failed_table_read_showed_zero_trades(ledger):
    """A table that cannot be read is `ok: false` with words, never an empty list that reads as
    zero. The other sources are still drawn."""
    conn, path = ledger
    predict(conn, at=BASE, occ=occ(401), signal="opening_drive")
    conn.execute("DROP TABLE long_term_prediction")
    conn.commit()
    out = _build(path)
    lt = find(out, DAY, "long_term", "what_if")
    assert lt["ok"] is False and lt["counts"] is None and lt["rows"] == []
    assert "long_term_prediction" in lt["note"]
    assert find(out, DAY, "opening_drive", "shadow")["ok"] is True
    src = {(s["table"], s["kind"]): s for s in out["sources"]}
    assert src[("long_term_prediction", "what_if")]["ok"] is False
    assert src[("long_term_prediction", "what_if")]["rows_read"] is None
    assert src[("shadow_prediction", "shadow")]["ok"] is True
    # the ledger itself unreadable: the paper block says so, it is not an empty list
    unread = _build(path, trips=None)
    paper = find(unread, DAY, "long_term", "paper")
    assert paper["ok"] is False and paper["counts"] is None and "ledger" in paper["note"]


def test_a_late_evening_trade_landed_on_tomorrows_date(ledger):
    """At 19:30 ET the UTC date is already tomorrow. A paper close, a prediction and a refusal
    from that evening belong to the Eastern day they happened on."""
    conn, path = ledger
    evening = dt.datetime(2026, 11, 18, 19, 30, tzinfo=ET)            # 00:30 UTC on 19 Nov
    assert evening.astimezone(dt.UTC).date() == dt.date(2026, 11, 19)
    predict(conn, at=evening, occ=occ(401), signal="macd_rsi", resolution=None)
    rejection(conn, as_of=evening.astimezone(dt.UTC).isoformat(), rule="R7")
    out = _build(path, trips=[trip(closed=evening)], now=evening + dt.timedelta(minutes=15))
    assert [d["date"] for d in out["days"]] == [DAY], "tomorrow is not a day yet"
    assert find(out, DAY, "macd_rsi", "shadow")["counts"]["rows"] == 1
    assert find(out, DAY, "long_term", "paper")["counts"]["rows"] == 1
    assert out["days"][0]["refusals"]["total"] == 1


def test_a_refusal_near_the_clock_change_landed_on_the_wrong_day(ledger):
    """`rejection.as_of` is UTC text. A hard-coded offset puts a row either side of 1 Nov on the
    wrong Eastern day: 04:30 UTC is 23:30 EST on Sunday 1 Nov and 00:30 EDT on Saturday 31 Oct."""
    conn, path = ledger
    for stamp in ("2026-11-02T04:30:00+00:00",     # Sun 1 Nov 23:30 EST: not Monday
                  "2026-11-02T05:30:00+00:00",     # Mon 2 Nov 00:30 EST: Monday
                  "2026-10-31T03:30:00+00:00",     # Fri 30 Oct 23:30 EDT: Friday
                  "2026-10-31T04:30:00+00:00"):    # Sat 31 Oct 00:30 EDT: not Friday
        rejection(conn, as_of=stamp)
    monday = dt.datetime(2026, 11, 2, 12, 0, tzinfo=ET)
    out = _build(path, now=monday, days=2)
    by_day = {d["date"]: d["refusals"]["total"] for d in out["days"]}
    assert by_day == {"2026-11-02": 1, "2026-10-30": 1}


def test_a_capped_what_if_record_looked_like_no_picks(ledger):
    """The confidence-refusal writer stops at 100 rows a day. A page that shows 100 rows without
    that fact reads as "no picks since 14:09". The ceiling says used, max and when it stopped."""
    conn, path = ledger
    last = None
    for i in range(100):
        last = BASE + dt.timedelta(seconds=30 * i)
        predict(conn, at=last, occ=occ(400 + i % 17), signal=CONFIDENCE_REFUSAL_SIGNAL,
                risk_allowed=False, rule="CONFIDENCE_BELOW_THRESHOLD", resolution=None)
    out = _build(path)
    cap = next(c for c in out["days"][0]["ceilings"]
               if c["key"] == "shadow_confidence_refusal_max_rows_per_day")
    assert (cap["used"], cap["max"], cap["reached"]) == (100, 100, True)
    assert cap["reached_at"] == last.astimezone(ET).isoformat()
    short = _build(path, config={**CFG, "shadow_confidence_refusal_max_rows_per_day": 150})
    cap = next(c for c in short["days"][0]["ceilings"]
               if c["key"] == "shadow_confidence_refusal_max_rows_per_day")
    assert (cap["used"], cap["max"], cap["reached"], cap["reached_at"]) == (100, 150, False, None)
    # a ceiling nobody could read is unknown, never a default and never "not reached"
    blind = _build(path, config={})
    cap = next(c for c in blind["days"][0]["ceilings"]
               if c["key"] == "shadow_confidence_refusal_max_rows_per_day")
    assert (cap["max"], cap["reached"], cap["reached_at"]) == (None, None, None)


def test_the_cap_was_missing_on_a_busy_day(ledger):
    """274 long_term rows a day, polled every 5 s through a public tunnel: at most 60 rows per
    kind per strategy per day, and the rest counted, not dropped silently."""
    conn, path = ledger
    for i in range(130):                                          # 130 distinct contracts
        predict(conn, at=BASE + dt.timedelta(seconds=i), occ=occ(200 + i), signal="long_term",
                risk_allowed=False, rule="R7", resolution=None, hold_h=1.0)
    block = find(_build(path), DAY, "long_term", "what_if")
    assert block["counts"]["rows"] == 130 and block["counts"]["contracts"] == 130
    assert len(block["rows"]) == trades_view.ROW_CAP == 60
    assert block["rows_omitted"] == 70
    stamps = [r["at"] for r in block["rows"]]
    assert stamps == sorted(stamps, reverse=True), "the newest 60 are kept, newest first"


def test_a_collapsed_row_did_not_say_how_many_rows_it_held(ledger):
    """The same contract and gate inside one hold window is one row that says how many rows it
    holds. The next hold window is the next observation, not a repeat. Totals count every row."""
    conn, path = ledger
    for i in range(10):                                           # one window, ten checks
        predict(conn, at=BASE + dt.timedelta(minutes=1, seconds=i), occ=occ(999),
                signal="long_term", risk_allowed=False, rule="R7", resolution=None, hold_h=1.0)
    for i in range(5):                                            # the next window
        predict(conn, at=BASE + dt.timedelta(hours=3, seconds=i), occ=occ(999),
                signal="long_term", risk_allowed=False, rule="R7", resolution=None, hold_h=1.0)
    predict(conn, at=BASE + dt.timedelta(minutes=1, seconds=30), occ=occ(999), signal="long_term",
            risk_allowed=False, rule="R9;R7", resolution=None, hold_h=1.0)   # another gate
    block = find(_build(path), DAY, "long_term", "what_if")
    assert block["counts"]["rows"] == 16 and block["counts"]["rows_collapsed"] == 13
    assert sorted((r["gate"], r["repeats"]) for r in block["rows"]) == [
        ("R7", 5), ("R7", 10), ("R9;R7", 1)]


def test_sources_were_keyed_per_table_and_not_per_kind(ledger):
    """`shadow_prediction` holds the bot's own rows AND the counterfactual rows. A counterfactual
    written a minute ago must not make the own-pick source look fresh
    (`test_a_confidence_refusal_row_made_the_shadow_page_look_fresh`)."""
    conn, path = ledger
    old = BASE - dt.timedelta(days=1)                              # Tuesday: an own pick
    predict(conn, at=old, occ=occ(401), signal="opening_drive", resolution=None)
    recent = BASE + dt.timedelta(hours=5, minutes=58)
    predict(conn, at=recent, occ=occ(402), signal=RICH_LIFTED_SIGNAL, risk_allowed=False,
            rule="RICH_SKIP", resolution=None)
    out = _build(path, now=CLOSE)
    src = {(s["table"], s["kind"]): s for s in out["sources"]}
    own = src[("shadow_prediction", "shadow")]
    what_if = src[("shadow_prediction", "what_if")]
    assert own["newest_row_at"] == old.astimezone(ET).isoformat()
    assert what_if["newest_row_at"] == recent.astimezone(ET).isoformat()
    assert own["age_s"] > 20 * 3600 and what_if["age_s"] < 600
    keys = [(s["table"], s["kind"]) for s in out["sources"]]
    assert len(keys) == len(set(keys)) == 7
    assert ("long_term_prediction", "what_if") in keys and ("fill", "paper") in keys


def test_only_a_source_with_a_measured_cadence_is_ever_called_stale(ledger):
    """Event-driven writers (a row exists when a candidate does) say "cadence not measured" and
    are never stale. The MACD/RSI bar writer writes one row per closed five-minute bar, and is
    judged only inside its own signal window."""
    conn, path = ledger
    bar(conn, day=DAY, bar_ts="2026-11-18T15:00:00+00:00", status="no-signal", side=None)
    midday = dt.datetime(2026, 11, 18, 12, 0, tzinfo=ET)
    out = _build(path, now=midday)
    src = {(s["table"], s["kind"]): s for s in out["sources"]}
    measured = [k for k, s in src.items() if s["cadence_s"] is not None]
    assert measured == [("macd_rsi_bar", "blocked")]
    for key, s in src.items():
        if key != ("macd_rsi_bar", "blocked"):
            assert s["stale"] is None and s["cadence_note"] == "cadence not measured", key
    assert src[("macd_rsi_bar", "blocked")]["stale"] is True, (
        "the newest bar closed at 10:00 ET and it is 12:00: stale after three bars")
    # after the signal window the writer rests: not judged, not called stale
    late = dt.datetime(2026, 11, 18, 15, 45, tzinfo=ET)
    assert {(s["table"], s["kind"]): s for s in _build(path, now=late)["sources"]}[
        ("macd_rsi_bar", "blocked")]["stale"] is None
    # a config that cannot say when the window is cannot judge staleness
    blind = _build(path, now=midday, config={})
    assert {(s["table"], s["kind"]): s for s in blind["sources"]}[
        ("macd_rsi_bar", "blocked")]["stale"] is None


def test_an_outage_was_counted_as_a_market_condition(ledger):
    """A row whose outcome fell inside a degraded window is left out of the counts and counted:
    "periods when the system was degraded are excluded"."""
    conn, path = ledger
    predict(conn, at=BASE, occ=occ(401), signal="macd_rsi", hold_h=1.0, pnl=-30.0,
            resolution="LOSS")                                      # outcome 11:00 ET
    predict(conn, at=BASE + dt.timedelta(hours=3), occ=occ(402), signal="macd_rsi", hold_h=1.0,
            resolution="WIN", pnl=25.0)                              # outcome 14:00 ET
    host_gap(conn, start=BASE + dt.timedelta(minutes=30), end=BASE + dt.timedelta(minutes=100))
    out = _build(path)
    block = find(out, DAY, "macd_rsi", "shadow")
    assert block["counts"]["rows"] == 1 and block["counts"]["excluded_degraded"] == 1
    assert [r["contract"] for r in block["rows"]] == [occ(402)]
    assert out["days"][0]["excluded_degraded"] == 1
    assert out["degraded"]["excluded_rows"] == 1
    assert out["degraded"]["ok"] is True and len(out["degraded"]["windows"]) == 1


def test_desk_readings_were_listed_as_trades(ledger):
    """152 desk readings a day are readings, not trades: one count line and no rows."""
    conn, path = ledger
    desk_reading(conn, at=BASE, name="momentum", confidence=0.31)
    desk_reading(conn, at=BASE, name="conviction", confidence=0.47, quote_age_s=2.0)
    desk_reading(conn, at=BASE + dt.timedelta(minutes=1), name="momentum", confidence=0.22)
    out = _build(path)
    desk = out["days"][0]["desk"]
    assert (desk["readings"], desk["with_intent"], desk["cycles"]) == (3, 1, 2)
    assert (desk["highest_confidence"], desk["highest_signal"]) == (0.47, "conviction")
    assert find(out, DAY, "signal_desk", "shadow")["rows"] == []
    assert find(out, DAY, "signal_desk", "what_if")["rows"] == []


def test_a_blocked_signal_was_listed_twice(ledger):
    """`refused-by-*`, `proposed` and `filled` bars already have a row elsewhere. Only a signal
    that never reached a priced row (`no-contract`, `blocked:*`) is a blocked row."""
    conn, path = ledger
    outcomes = ["none", "no-contract", "blocked:stale quote", "refused-by-R7", "proposed", "filled"]
    for i, outcome in enumerate(outcomes):
        bar(conn, day=DAY, bar_ts=f"2026-11-18T15:{i:02d}:00+00:00", outcome=outcome,
            ret_30m_bp=12.5 if outcome == "no-contract" else None)
    out = _build(path)
    block = find(out, DAY, "macd_rsi", "blocked")
    assert sorted(r["gate"] for r in block["rows"]) == ["blocked:stale quote", "no-contract"]
    assert block["counts"] == {"rows": 2, "bars": 6, "signals": 6}
    nc = next(r for r in block["rows"] if r["gate"] == "no-contract")
    assert nc["entry"] is None and nc["exit"] is None and nc["pnl_dollars"] is None
    assert nc["und_30m_bp"] == 12.5 and nc["result"] == "blocked"
    assert nc["pnl_basis"] == trades_view.PNL_BASIS["blocked"]


def test_a_simulator_fill_was_shown_as_a_paper_trade(ledger):
    """Paper is the Webull paper account only. A simulator round trip is counted aside."""
    _conn, path = ledger
    trips = [trip(closed=BASE + dt.timedelta(hours=2)),
             trip(closed=BASE + dt.timedelta(hours=3), exit_=4.60, reason="stop"),
             trip(closed=BASE + dt.timedelta(hours=4), venue="simulator")]
    block = find(_build(path, trips=trips), DAY, "long_term", "paper")
    c = block["counts"]
    assert (c["rows"], c["independent_wins"], c["independent_losses"]) == (2, 1, 1)
    assert c["independent_net"] == pytest.approx(-20.24, abs=0.01)     # 19.88 and -40.12
    assert block["other_venue"] == 1
    assert {r["pnl_basis"] for r in block["rows"]} == {trades_view.PNL_BASIS["paper"]}
    assert [r["result"] for r in block["rows"]] == ["loss", "win"]      # newest first
    assert all(r["gate"] in ("stop", "target") for r in block["rows"])
    assert all(r["independent"] is True for r in block["rows"])


def test_a_paper_trip_with_no_strategy_name_vanished_from_the_page(ledger):
    """A round trip is a trade whatever its opening order named. One with no strategy, or one nobody
    listed, is shown under its own name and never dropped."""
    _conn, path = ledger
    nameless = trip(closed=BASE + dt.timedelta(hours=2))
    nameless.why_bought.clear()
    old_name = trip(strategy="strategy_space", closed=BASE + dt.timedelta(hours=3))
    out = _build(path, trips=[nameless, old_name])
    assert find(out, DAY, "(unlabelled)", "paper")["counts"]["rows"] == 1
    assert find(out, DAY, "strategy_space", "paper")["counts"]["rows"] == 1
    assert find(out, DAY, "long_term", "paper")["counts"]["rows"] == 0


def test_a_signal_desk_paper_trip_landed_in_its_own_sub_signal_block(ledger):
    """A signal_desk fill is tagged with its sub-signal ("mean_reversion"); its shadow rows are
    grouped by `strategy_group_of`. The paper trip must land in the same signal_desk block, not in
    a block named after the sub-signal (item 17 review, S2)."""
    conn, path = ledger
    predict(conn, at=BASE, occ=occ(401), signal="mean_reversion")
    out = _build(path, trips=[trip(strategy="mean_reversion", occ_symbol=occ(402),
                                   closed=BASE + dt.timedelta(hours=3))])
    names = [s["name"] for s in out["days"][0]["strategies"]]
    assert "mean_reversion" not in names, names
    assert find(out, DAY, "signal_desk", "paper")["counts"]["rows"] == 1
    assert find(out, DAY, "signal_desk", "paper")["rows"][0]["signal"] == "mean_reversion", (
        "the row keeps the raw tag the order carried")
    assert [r["contract"] for r in find(out, DAY, "signal_desk", "shadow")["rows"]] == [occ(401)]


def test_a_degraded_window_that_could_not_be_read_looked_like_a_healthy_day(ledger):
    """No windows read is not "no windows": the payload says nothing was excluded and why."""
    conn, path = ledger
    predict(conn, at=BASE, occ=occ(401), signal="macd_rsi")
    conn.execute("DROP TABLE rejection")
    conn.commit()
    out = _build(path)
    # host_gaps() reads no gaps rather than raise, so the detector can run on the rejection table
    # alone; with the rejection table gone the windows cannot be read at all.
    assert out["degraded"]["ok"] is False and out["degraded"]["note"]
    assert find(out, DAY, "macd_rsi", "shadow")["counts"]["rows"] == 1
    assert out["days"][0]["refusals"]["ok"] is False


def test_the_days_come_from_the_exchange_calendar():
    """Holidays are not days, and the day is Eastern. Thanksgiving week 2026: Thursday 26 Nov is
    a closure, and Friday 27 Nov closes at 13:00."""
    friday = dt.datetime(2026, 11, 27, 9, 0, tzinfo=ET)
    days = trades_view.session_days(friday, 3)
    assert days == [dt.date(2026, 11, 27), dt.date(2026, 11, 25), dt.date(2026, 11, 24)]
    saturday = dt.datetime(2026, 11, 28, 12, 0, tzinfo=ET)
    assert trades_view.session_days(saturday, 1) == [dt.date(2026, 11, 27)]
    with pytest.raises(ValueError):
        trades_view.session_days(dt.datetime(2026, 11, 27, 9, 0), 1)       # naive is an error
