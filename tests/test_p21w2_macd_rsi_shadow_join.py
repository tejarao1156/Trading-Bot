"""P-7 (W2-PAGE, UI-N19, 21 Nov 2026): the Paper tab's MACD/RSI row read "no-contract" while the Shadow box listed
a closed shadow trade from the same bar.

`macd_rsi_bar.outcome` is the LATEST cycle's word (`set_outcome` replaces any outcome but `filled`), so a bar whose
first cycle priced a contract (a shadow row was written) and whose later cycle found none reads "no-contract" for
ever, beside a shadow trade that really was taken from it. No schema change: `/api/macd_rsi` joins each bar to
`shadow_prediction` (`signal = 'macd_rsi'`) at read time, on the bar's contract and the window from the bar's open
to five minutes after its close, and serves every such row as `shadow`. The page words the outcome
"no contract at the last look; a contract passed earlier" when a row exists and draws every row under the bar.

The outcome word is the producing code's (`trades_view.BLOCKED_OUTCOMES`, which `app._macd_rsi_*` writes), never typed.
"""
from __future__ import annotations

import datetime as dt

from tbot.shadow_learning.storage import macd_rsi as store
from tbot.storage.shadow import record_shadow_candidate
from tbot.web import api as api_mod
from tbot.web.trades_view import BLOCKED_OUTCOMES
from tests.page_harness import js, run_page
from tests.test_macd_rsi_dashboard import FRIDAY, at, migrated, published, record, state_for

NO_CONTRACT = BLOCKED_OUTCOMES[0]
OCC = "TSLA261127C00390000"
OTHER = "TSLA261127P00380000"
NOW = at(FRIDAY, 12, 30)


def _shadow(conn, *, cycle_at: dt.datetime, occ: str = OCC, signal: str = "macd_rsi", pnl: float | None = None,
            resolved: bool = False) -> None:
    right = "C" if "C0" in occ else "P"
    assert record_shadow_candidate(
        conn, cycle_at=cycle_at, market_date=FRIDAY, rank=1, occ_symbol=occ, root="TSLA", right=right,
        strike=390.0, expiry=dt.date(2026, 11, 27), dte=35, entry_price=6.10, bid=6.00, ask=6.10, mid=6.05,
        delta=0.4, gamma=0.01, theta=-0.1, vega=0.2, iv=0.5, spot=350.0, spot_source="x", signal=signal,
        confidence=0.4, hold_hours=1.0, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=cycle_at + dt.timedelta(hours=1))
    if resolved:
        stored = cycle_at.astimezone(dt.UTC).isoformat()                  # the writer stores UTC
        conn.execute("UPDATE shadow_prediction SET resolved=1, resolution=?, pnl_dollars=?, pnl_pct=?, "
                     "exit_price=?, exit_at=? WHERE cycle_at=? AND occ_symbol=?",
                     ("LOSS" if (pnl or 0) < 0 else "WIN", pnl, -0.25, 4.6,
                      (cycle_at + dt.timedelta(hours=1)).astimezone(dt.UTC).isoformat(), stored, occ))


def _bar_with_outcome(conn, hh: int, mm: int, *, occ: str | None = OCC, outcome: str = NO_CONTRACT):
    bar = record(conn, FRIDAY, hh, mm, status_="signal", side="call", reason="RSI 27 and the histogram turned up")
    assert store.set_outcome(conn, day=FRIDAY, bar_ts=bar, outcome=outcome, detail="no contract at the last look",
                             occ_symbol=occ)
    return bar


def _rows(conn):
    return api_mod._macd_rsi_payload(state_for(conn, published(NOW)), NOW)["rows"]


# ============================================================ the mistake: no-contract beside a closed shadow trade
def test_a_macd_rsi_bar_said_no_contract_while_its_shadow_trade_was_open(tmp_path):
    conn = migrated(tmp_path)
    bar = _bar_with_outcome(conn, 12, 5)
    _shadow(conn, cycle_at=bar + dt.timedelta(minutes=5, seconds=3), resolved=True, pnl=-15.0)
    conn.commit()
    row = _rows(conn)[0]
    assert row["outcome"] == NO_CONTRACT, "the premise: the bar still says no-contract"
    assert len(row["shadow"]) == 1, row["shadow"]
    shadow = row["shadow"][0]
    assert shadow["occ_symbol"] == OCC and shadow["resolution"] == "LOSS" and shadow["pnl_dollars"] == -15.0
    assert shadow["entry_price"] == 6.10 and shadow["cycle_at"]


def test_the_page_said_no_contract_and_showed_no_shadow_trade(tmp_path):
    conn = migrated(tmp_path)
    bar = _bar_with_outcome(conn, 12, 5)
    _shadow(conn, cycle_at=bar + dt.timedelta(minutes=5, seconds=3), resolved=True, pnl=-15.0)
    conn.commit()
    d = api_mod._macd_rsi_payload(state_for(conn, published(NOW)), NOW)
    html = run_page(f"renderMacdRsiRows({js(d)}); __out=__els['macdrsi-rows'].innerHTML;", tmp_path=tmp_path)
    assert "a contract passed earlier" in html, html
    assert "no contract at the last look" in html
    assert "$390 call" in html and "-$15.00" in html and "LOSS" in html, html


def test_a_bar_with_no_shadow_row_was_told_a_contract_passed_earlier(tmp_path):
    conn = migrated(tmp_path)
    _bar_with_outcome(conn, 12, 5)
    conn.commit()
    d = api_mod._macd_rsi_payload(state_for(conn, published(NOW)), NOW)
    assert d["rows"][0]["shadow"] == []
    html = run_page(f"renderMacdRsiRows({js(d)}); __out=__els['macdrsi-rows'].innerHTML;", tmp_path=tmp_path)
    assert "no contract at the last look" in html and "passed earlier" not in html, html


def test_the_bar_trail_joined_a_shadow_row_of_another_contract(tmp_path):
    """Same signal, same window, another contract: not this bar's trade."""
    conn = migrated(tmp_path)
    bar = _bar_with_outcome(conn, 12, 5)
    _shadow(conn, cycle_at=bar + dt.timedelta(minutes=5, seconds=3), occ=OTHER)
    _shadow(conn, cycle_at=bar + dt.timedelta(minutes=5, seconds=3), occ=OCC, signal="opening_drive")
    conn.commit()
    assert _rows(conn)[0]["shadow"] == [], "a row of another contract or another signal was joined"


def test_a_shadow_row_outside_the_bars_window_was_joined(tmp_path):
    conn = migrated(tmp_path)
    bar = _bar_with_outcome(conn, 12, 5)
    _shadow(conn, cycle_at=bar - dt.timedelta(minutes=1))                               # before the bar opened
    _shadow(conn, cycle_at=bar + dt.timedelta(minutes=5, seconds=3), occ=OCC)           # inside
    # the window ends five minutes after the bar's CLOSE (the bar closes at 12:10): 12:15:00 is the last instant
    too_late = bar + dt.timedelta(minutes=10, seconds=1)
    _shadow(conn, cycle_at=too_late)
    conn.commit()
    cycles = [s["cycle_at"] for s in _rows(conn)[0]["shadow"]]
    assert len(cycles) == 1, cycles
    assert dt.datetime.fromisoformat(cycles[0]) == bar + dt.timedelta(minutes=5, seconds=3)


def test_a_bar_with_two_shadow_rows_showed_one(tmp_path):
    conn = migrated(tmp_path)
    bar = _bar_with_outcome(conn, 12, 5)
    _shadow(conn, cycle_at=bar + dt.timedelta(minutes=5, seconds=3), resolved=True, pnl=-15.0)
    _shadow(conn, cycle_at=bar + dt.timedelta(minutes=6, seconds=3))
    conn.commit()
    rows = _rows(conn)[0]["shadow"]
    assert [s["resolution"] for s in rows] == ["LOSS", None], rows
    d = api_mod._macd_rsi_payload(state_for(conn, published(NOW)), NOW)
    html = run_page(f"renderMacdRsiRows({js(d)}); __out=__els['macdrsi-rows'].innerHTML;", tmp_path=tmp_path)
    assert html.count("$390 call") == 2, html


def test_one_shadow_row_was_drawn_under_two_bars(tmp_path):
    """Two bars, five minutes apart, on the same contract: the windows overlap for five minutes. A shadow row is
    attributed to ONE bar, the latest one that had already closed when the row was written."""
    conn = migrated(tmp_path)
    first = _bar_with_outcome(conn, 12, 5)
    second = _bar_with_outcome(conn, 12, 10)
    _shadow(conn, cycle_at=second + dt.timedelta(minutes=5, seconds=3))                  # 12:15:03: after BOTH closed
    conn.commit()
    by_bar = {dt.datetime.fromisoformat(r["bar_ts"]): r["shadow"] for r in _rows(conn)}
    assert len(by_bar[first]) == 0 and len(by_bar[second]) == 1, by_bar


def test_a_bar_with_no_contract_picked_joined_a_shadow_row(tmp_path):
    """A bar that never named a contract has nothing to join on: its list is empty, not a guess."""
    conn = migrated(tmp_path)
    bar = _bar_with_outcome(conn, 12, 5, occ=None)
    _shadow(conn, cycle_at=bar + dt.timedelta(minutes=5, seconds=3))
    conn.commit()
    assert _rows(conn)[0]["shadow"] == []


def test_an_unreadable_shadow_table_was_served_as_an_empty_list(tmp_path):
    """Unknown is not empty: with the table gone the bars still come, and each says its shadow rows are unknown."""
    conn = migrated(tmp_path)
    _bar_with_outcome(conn, 12, 5)
    conn.commit()
    conn.execute("DROP TABLE shadow_prediction")
    conn.commit()
    rows = _rows(conn)
    assert len(rows) == 1 and rows[0]["shadow"] is None, rows[0].get("shadow")
    html = run_page(f"renderMacdRsiRows({js({'rows': rows})}); __out=__els['macdrsi-rows'].innerHTML;",
                    tmp_path=tmp_path)
    assert "could not be read" in html and "passed earlier" not in html, html


def test_an_older_server_answer_without_the_shadow_key_changed_the_outcome(tmp_path):
    html = run_page(f"""
renderMacdRsiRows({js({'rows': [{'bar_ts': '2026-10-23T12:05:00-04:00', 'status': 'signal', 'side': 'call',
                                 'outcome': NO_CONTRACT, 'reason': 'x'}]})});
__out=__els['macdrsi-rows'].innerHTML;""", tmp_path=tmp_path)
    assert NO_CONTRACT in html or "no contract at the last look" in html
    assert "passed earlier" not in html


def test_a_shadow_text_was_drawn_as_markup(tmp_path):
    row = {"bar_ts": "2026-10-23T12:05:00-04:00", "status": "signal", "side": "call", "outcome": NO_CONTRACT,
           "reason": "x", "shadow": [{"cycle_at": "2026-10-23T12:10:03-04:00", "occ_symbol": OCC, "entry_price": 6.1,
                                      "risk_allowed": 1, "refusing_rule": "<img src=x onerror=alert(1)>",
                                      "resolved": 1, "resolution": "<b>x</b>", "pnl_dollars": -15.0,
                                      "pnl_pct": -0.25, "exit_price": 4.6, "exit_at": None}]}
    html = run_page(f"renderMacdRsiRows({js({'rows': [row]})}); __out=__els['macdrsi-rows'].innerHTML;",
                    tmp_path=tmp_path)
    assert "<img" not in html and "<b>x</b>" not in html


def test_the_page_matched_an_outcome_word_the_bot_no_longer_writes():
    """The page's word is the one `app.py` writes and `trades_view` counts as blocked."""
    import re
    from pathlib import Path

    from tests.p21_exit_texts import source_texts
    root = Path(__file__).resolve().parents[1] / "src" / "tbot"
    page = (root / "web" / "static" / "index.html").read_text(encoding="utf-8")
    word = re.search(r'const MR_NO_CONTRACT="([^"]+)"', page).group(1)
    assert word == NO_CONTRACT, (word, NO_CONTRACT)
    assert word in source_texts(root / "app.py"), "app.py no longer writes this outcome"
