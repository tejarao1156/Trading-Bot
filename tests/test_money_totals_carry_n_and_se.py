"""MONEY-FIGURES step 2 (plan row 30; E7 #70, INV-11 #164): a money total the payloads serve carried a count and no standard
error, so the page drew a bare net. Every total now carries its n beside it and either an SE or the reason it has none
(``se_why``); a one-session block has no SE, because the lots of one day are not independent draws; a window over several
sessions also carries the session-clustered SE and its bound (CR1, the formula of ``api._clustered_se``)."""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.research import pnl_summary as ps
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import RoundTrip, pnl_summary
from tbot.web import trades_view
from tests.all_trades_support import BASE, CLOSE, find, occ, predict, read_only, trip

NOW = dt.datetime(2026, 11, 24, 17, 0, tzinfo=ET)                    # Tuesday 24 Nov 2026
DAY = "2026-11-18"
CFG = {"shadow_confidence_refusal_max_rows_per_day": 100,
       "shadow_rich_lifted_max_rows_per_day": 600, "shadow_arms_max_rows_per_day": 6,
       "macd_rsi_first_signal_min": 5.0, "macd_rsi_last_signal_min": 330.0}


def _lot(day: dt.date, hour: int, net: float, *, venue: str = "webull", strategy: str = "long_term", n: int = 0) -> RoundTrip:
    """A round trip that nets exactly ``net`` dollars after fees (zero fees, one contract)."""
    opened = dt.datetime.combine(day, dt.time(hour, 0), tzinfo=ET)
    return RoundTrip(occ_symbol=f"TSLA261218P00{300 + n}000", quantity=1, entry_price=5.00, exit_price=5.00 + net / 100.0,
                     entry_fees=0.0, exit_fees=0.0, opened_at=opened, closed_at=opened + dt.timedelta(minutes=20),
                     why_bought={"strategy": strategy}, why_sold={"reason": "long_term_target"},
                     entry_venue=venue, exit_venue=venue)


MON, TUE = dt.date(2026, 11, 23), dt.date(2026, 11, 24)


def _two_sessions() -> list[RoundTrip]:
    """Monday three winners, Tuesday three losers: a high design effect (the lots of a day move together)."""
    return [_lot(MON, 10, 100.0, n=1), _lot(MON, 11, 120.0, n=2), _lot(MON, 12, 80.0, n=3),
            _lot(TUE, 10, -50.0, n=4), _lot(TUE, 11, -70.0, n=5), _lot(TUE, 12, -30.0, n=6)]


def _money_dicts(out: dict) -> list[tuple[str, dict]]:
    """Every dict of a ``pnl_summary`` payload that holds a money total (``net``), with its path."""
    found = []
    for name in ("today", "week", "all_time"):
        window = out[name]
        found.append((name, window))
        found.extend((f"{name}.tiers[{i}]", t) for i, t in enumerate(window.get("tiers", ())))
        found.append((f"{name}.book_total", window["book_total"]))
    found.extend((f"by_day[{d['day']}]", d) for d in out["by_day"])
    return found


# ------------------------------------------------------------------ /api/pnl (storage.roundtrips.pnl_summary)
def test_a_money_total_was_shown_without_its_sample_size():
    out = pnl_summary(_two_sessions(), now=NOW)
    for path, d in _money_dicts(out):
        if d.get("net") is None:
            continue
        n = d["trades"]
        assert isinstance(n, int) and n > 0, f"{path}: a net with no count beside it"
        if path.startswith("by_day"):                           # a day row is one session: its n is the lots of that session
            continue
        assert "mean" in d and "sessions" in d, f"{path}: a total with its count and no mean or session count: {sorted(d)}"
        assert d["mean"] == pytest.approx(d["net"] / n, abs=0.006), f"{path}: the mean is not net / n"


def test_a_money_total_was_served_without_n_and_se():
    """INV-11: every money total has an `se` or says why it has none. The page draws "SE n/a (why)", never a bare number."""
    out = pnl_summary(_two_sessions(), now=NOW)
    seen = 0
    for path, d in _money_dicts(out):
        if d.get("net") is None:
            continue
        seen += 1
        assert "se" in d and "se_why" in d, f"{path}: a money total with no `se` key and no reason: {sorted(d)}"
        assert d["se"] is not None or d["se_why"], f"{path}: no SE and no reason"
    assert seen >= 9, "the walk did not reach the windows, the tiers, the book total and the day rows"


def test_a_single_session_total_got_a_standard_error_it_cannot_have():
    out = pnl_summary(_two_sessions(), now=NOW)
    today = out["today"]
    assert today["trades"] == 3 and today["sessions"] == 1
    assert today["se"] is None and today["lower"] is None and today["se_sessions"] is None
    assert "one session" in today["se_why"], today["se_why"]
    assert today["mean"] == pytest.approx(-50.0)
    for row in out["by_day"]:
        assert row["se"] is None and "one session" in row["se_why"], row


def test_the_se_treated_lots_of_one_day_as_independent():
    """Six lots on two sessions, the first three all winners and the last three all losers. Counting the lots as independent
    gives a small SE; clustering on the session gives the real one (it is the exit-arms formula)."""
    out = pnl_summary(_two_sessions(), now=NOW)
    week, all_time = out["week"], out["all_time"]
    assert all_time["trades"] == 6 and all_time["sessions"] == 2
    values = [100.0, 120.0, 80.0, -50.0, -70.0, -30.0]
    expected = ps.summarize(values, session_keys=[MON] * 3 + [TUE] * 3)
    assert all_time["se"] == pytest.approx(expected.se, abs=0.006) and all_time["se"] is not None
    assert all_time["se_sessions"] == pytest.approx(expected.se_sessions, abs=0.006)
    assert all_time["se_sessions"] > 1.5 * all_time["se"], "the clustered SE must be larger when the days move together"
    assert all_time["lower"] == pytest.approx(expected.lower, abs=0.006)
    assert all_time["lower_sessions"] == pytest.approx(expected.lower_sessions, abs=0.006)
    assert week["se_sessions"] == all_time["se_sessions"], "this week holds both sessions"


def test_a_window_with_no_headline_carried_the_se_keys():
    """Several tiers and no recorded one: no single total, and so no SE; the keys are there and say why."""
    sim = [_lot(MON, 10, 10.0, venue="simulator", n=1), dataclasses.replace(_lot(MON, 11, 5.0, n=2), exit_venue="simulator")]
    out = pnl_summary(sim, now=NOW)
    w = out["all_time"]
    assert w["net"] is None and w["tier"] is None
    for key in ("mean", "se", "lower", "sessions", "se_sessions", "lower_sessions"):
        assert key in w and w[key] is None, key
    assert w["se_why"], "no reason was given for the missing SE of a window with no headline"


def test_the_tier_totals_and_the_headline_agree_on_the_se():
    """Each tier row and the headline come out of one function (`_totals`), so a tier that is the headline has its figures."""
    out = pnl_summary(_two_sessions(), now=NOW)
    head = out["all_time"]
    own = next(t for t in head["tiers"] if t["tier"] == head["tier"])
    for key in ("trades", "net", "mean", "se", "lower", "sessions", "se_sessions", "lower_sessions", "se_why"):
        assert own[key] == head[key], key


# ------------------------------------------------------------------ /api/all_trades (web.trades_view)
@pytest.fixture()
def ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    yield conn, path
    conn.close()


def _build(path, trips=()):
    ro = read_only(path)
    try:
        return trades_view.build(ro, list(trips), now=CLOSE, days=1, stale_cycles=3, config=CFG)
    finally:
        ro.close()


def test_a_paper_block_total_was_served_without_its_se_or_the_reason(ledger):
    _conn, path = ledger
    closed = dt.datetime(2026, 11, 18, 13, 0, tzinfo=ET)
    trips = [dataclasses.replace(trip(closed=closed + dt.timedelta(hours=i), exit_=5.0 + net / 100.0),
                                 opened_at=closed + dt.timedelta(hours=i, minutes=-30), entry_fees=0.0, exit_fees=0.0)
             for i, net in enumerate((40.0, -10.0, 25.0))]
    c = find(_build(path, trips), DAY, "long_term", "paper")["counts"]
    assert c["lots"] == 3 and c["independent_n"] == 3
    for key, n_key, net_key in (("summary", "independent_n", "independent_net"), ("lots_summary", "lots", "lots_net")):
        s = c[key]
        assert s["n"] == c[n_key] and s["total"] == c[net_key], (key, s)
        assert s["se"] is None and "one session" in s["se_why"], s
        assert s["mean"] == pytest.approx(c[net_key] / c[n_key], abs=0.006)
        assert s["unit"] == ("window" if key == "summary" else "lot")


def test_a_shadow_or_what_if_block_total_was_served_without_its_se_or_the_reason(ledger):
    conn, path = ledger
    for i, pnl in enumerate((30.0, -20.0, 10.0, -40.0)):
        predict(conn, at=BASE + dt.timedelta(hours=i * 2), occ=occ(400 + i), signal="opening_drive",
                risk_allowed=False, rule="R7", resolution="WIN" if pnl > 0 else "LOSS", pnl=pnl)
    c = find(_build(path), DAY, "opening_drive", "what_if")["counts"]
    s = c["summary"]
    assert c["independent_net"] is not None
    assert s["n"] == c["independent_n"] and s["total"] == c["independent_net"] and s["unit"] == "window"
    assert s["se"] is None and "one session" in s["se_why"], s
    assert s["label"] == "insufficient" and c["verdict"] == "insufficient"


def test_a_block_with_no_graded_row_served_a_summary_of_nothing_not_a_zero(ledger):
    conn, path = ledger
    predict(conn, at=BASE, occ=occ(401), signal="opening_drive", risk_allowed=False, rule="R7", resolution=None)
    c = find(_build(path), DAY, "opening_drive", "what_if")["counts"]
    assert c["independent_net"] is None
    assert c["summary"]["n"] == 0 and c["summary"]["mean"] is None and c["summary"]["total"] is None, c["summary"]


def test_the_method_sentence_was_repeated_in_every_summary(ledger):
    """N6 of the review: the 155-character method sentence rode in every block's summary (150 copies at days=5, 10.5% of the payload).
    It is served once, at the top (`summary_method`); a block's summary keeps every number and the reason, and no sentence."""
    import json

    _conn, path = ledger
    closed = dt.datetime(2026, 11, 18, 13, 0, tzinfo=ET)
    trips = [dataclasses.replace(trip(closed=closed + dt.timedelta(hours=i), exit_=5.0 + net / 100.0),
                                 opened_at=closed + dt.timedelta(hours=i, minutes=-30), entry_fees=0.0, exit_fees=0.0)
             for i, net in enumerate((40.0, -10.0, 25.0))]
    payload = _build(path, trips)
    assert payload["summary_method"] == ps.METHOD_SENTENCE
    c = find(payload, DAY, "long_term", "paper")["counts"]
    assert c["summary"]["n"] == 3 and c["lots_summary"]["n"] == 3 and "method" not in c["summary"] and "method" not in c["lots_summary"]
    assert json.dumps(payload).count(ps.METHOD_SENTENCE) == 1, "the sentence is served once, not once a block"
    assert ps.summary_json(ps.summarize([1.0, 2.0]))["method"] == ps.METHOD_SENTENCE, "the leaf's own JSON still carries it"
