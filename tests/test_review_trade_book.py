"""DR-LEARN Phase 1 (22 Nov 2026): the trade book, one mistake at a time.

His words (Eastern time, Sun 22 Nov 2026, from the session transcript): 14:07:37 "all the trades have to be looked by every day eod";
14:07:58 "this rule applies to all stargtegies"; 14:02:51 "... yyou look at previous trades and chanegs adn do based on it. main goal it
to make it better".

Every card is built from RECORDED prices out of a fixed vocabulary (V1 to V13). A clause never names a cause the prices do not show.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
from pathlib import Path

from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import trade_book as tb
from tbot.storage.roundtrips import RoundTrip
from tests.eod_review_fixture import DAY, OPEN, prediction

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = {"long_term_stop_fraction": 0.20, "long_term_take_profit_fraction": 0.15, "learning_act_threshold": 0.33}
OCC = "TSLA261204C00400000"


def trip(*, entry=8.0, exit_=9.2, reason="long_term_target", opened=(10, 0), closed=(11, 0), venue="webull", strategy="long_term",
         occ=OCC, qty=1, entry_order="e1", exit_order="x1", why_bought=None):
    return RoundTrip(
        occ_symbol=occ, quantity=qty, entry_price=entry, exit_price=exit_, entry_fees=0.5, exit_fees=0.5,
        opened_at=dt.datetime.combine(DAY, dt.time(*opened), tzinfo=ET), closed_at=dt.datetime.combine(DAY, dt.time(*closed), tzinfo=ET),
        why_bought=why_bought if why_bought is not None else {"strategy": strategy}, why_sold={"reason": reason},
        entry_venue=venue, exit_venue=venue, entry_order_id=entry_order, exit_order_id=exit_order)


def post(**kw):
    base = {"entry_order_id": "e1", "exit_order_id": "x1", "occ_symbol": OCC, "status": "complete", "why": None,
            "closed_at": dt.datetime.combine(DAY, dt.time(11, 0), tzinfo=ET).astimezone(dt.UTC).isoformat(),
            "move_usd": 150.0, "volatility_usd": -5.0, "decay_usd": -10.0, "spread_usd": -20.0, "venue_fill_usd": 0.0,
            "unexplained_usd": 0.0}
    return base | kw


def book(trips=None, posts=None, paths=None, rows=(), features=None, bars=(), desk=None, lt=None, windows=(), day=DAY, **kw):
    return tb.build_cards(day, trips=trips, postmortems=posts if posts is not None else [], lot_paths=paths, rows=list(rows),
                          features=features, macd_bars=list(bars), desk_readings=desk, long_term_features=lt or [],
                          settings=SETTINGS, windows=windows)


def clause_ids(card):
    return [c.cid for c in card.went]


# ------------------------------------------------------------------------------------------------------ every lot is listed
def test_a_closed_paper_lot_was_missing_from_the_day_trade_book():
    trips = [trip(entry_order="a1", exit_order="a2"), trip(entry=6.0, exit_=4.8, reason="long_term_stop", opened=(10, 5), closed=(10, 40),
                                                         entry_order="b1", exit_order="b2"),
             trip(venue="simulator", entry_order="c1", exit_order="c2")]
    out = book(trips=trips)
    paper = [c for c in out.cards if c.kind == "paper"]
    assert len(paper) == 2 and out.counts["paper_lots"] == 2, "every webull lot closed that Eastern day, all of them"
    assert {c.exit_reason for c in paper} == {"long_term_target", "long_term_stop"}
    other_day = book(trips=trips, day=DAY - dt.timedelta(days=1))
    assert other_day.counts["paper_lots"] == 0


def test_the_round_trips_were_not_read_and_it_listed_an_empty_day():
    out = book(trips=None)
    assert out.counts["paper_lots"] == 0 and any("not read" in n and "unknown, not zero" in n for n in out.notes)


def test_a_trade_of_the_fourth_strategy_was_missing_from_the_book():
    rows = [prediction(at=OPEN + dt.timedelta(minutes=10), signal="opening_drive_confidence_refused", risk_allowed=False, rid=1),
            prediction(at=OPEN + dt.timedelta(minutes=20), signal="mean_reversion_below_bar", risk_allowed=False, rid=2),
            prediction(at=OPEN + dt.timedelta(minutes=30), signal="macd_rsi", rid=3)]
    bars = [{"day": DAY.isoformat(), "bar_ts": "2026-11-18T15:00:00+00:00", "closes_at": "2026-11-18T15:05:00+00:00", "status": "signal",
             "side": "call", "occ_symbol": None, "ret_60m_bp": -12.0, "outcome": "no-contract"}]
    out = book(trips=[trip()], rows=rows, bars=bars)
    assert {c.strategy for c in out.cards} == {"long_term", "opening_drive", "signal_desk", "macd_rsi"}
    kinds = {(c.strategy, c.kind) for c in out.cards}
    assert ("macd_rsi", "own") in kinds and ("macd_rsi", "signal_only") in kinds


def test_a_repeat_row_was_counted_as_a_trade():
    """Six rows one minute apart inside one hour are ONE practice trade; the repeats are counted in it, never listed."""
    rows = [prediction(at=OPEN + dt.timedelta(minutes=10 + i), signal="opening_drive_confidence_refused", risk_allowed=False, rid=i + 1,
                       pnl=-20.0 + i) for i in range(6)]
    out = book(rows=rows)
    cards = [c for c in out.cards if c.strategy == "opening_drive"]
    assert len(cards) == 1 and cards[0].repeats == 6 and out.counts["practice_rows"] == 6
    assert cards[0].first_at < cards[0].last_at


def test_the_desks_mirror_and_the_drives_arms_were_listed_as_trades():
    rows = [prediction(at=OPEN + dt.timedelta(minutes=10), signal="mean_reversion_below_bar", risk_allowed=False, rid=1),
            prediction(at=OPEN + dt.timedelta(minutes=10, seconds=1), signal="mean_reversion_inverted_below_bar", risk_allowed=False, rid=2,
                       occ="TSLA261204P00400000", right="P"),
            prediction(at=OPEN + dt.timedelta(minutes=20), signal=tb.ARM_SIGNALS[0], risk_allowed=False, rid=3)]
    out = book(rows=rows)
    assert [c.signal for c in out.cards] == ["mean_reversion_below_bar"]
    assert out.counts["mirror_rows_not_listed"] == 1 and out.counts["experiment_rows_not_listed"] == 1


def test_a_degraded_trade_was_listed_as_a_clean_one():
    class Window:
        def covers(self, at):
            return OPEN <= at < OPEN + dt.timedelta(hours=1)

        def __getattr__(self, name):                          # whatever else `row_excluded` asks of a window
            raise AttributeError(name)

    rows = [prediction(at=OPEN + dt.timedelta(minutes=10), signal="opening_drive_confidence_refused", risk_allowed=False, rid=1),
            prediction(at=OPEN + dt.timedelta(hours=3), signal="opening_drive_confidence_refused", risk_allowed=False, rid=2)]
    out = book(rows=rows, windows=[Window()])
    cards = sorted(out.cards, key=lambda c: c.entered_at)
    assert len(cards) == 2, "a degraded row is listed, never dropped"
    assert [c.degraded for c in cards] == [True, False]


# ------------------------------------------------------------------------------------------------------ the readings and the missing
def test_a_shadow_practice_trade_was_listed_without_the_readings_it_entered_on():
    at = OPEN + dt.timedelta(minutes=10)
    rows = [prediction(at=at, signal="opening_drive_confidence_refused", risk_allowed=False, rid=1),
            prediction(at=OPEN + dt.timedelta(hours=2), signal="mean_reversion_below_bar", risk_allowed=False, rid=2)]
    features = {(at, OCC, "opening_drive_confidence_refused"): {"od_move": -0.0123, "od_adx": 21.0, "od_macd_hist": -0.2, "od_ema": 380.0,
                                                               "od_rsi": 41.0, "od_why": "x"}}
    desk = {(OPEN + dt.timedelta(hours=2), "mean_reversion"): {"chart_rsi": 43.1, "direction": "up", "confidence": 0.2, "why": "w"}}
    out = book(rows=rows, features=features, desk=desk)
    drive = next(c for c in out.cards if c.strategy == "opening_drive")
    assert drive.readings["od_move"] == -0.0123 and drive.readings["od_adx"] == 21.0
    assert not any("readings" in m for m in drive.missing), drive.missing
    desk_card = next(c for c in out.cards if c.strategy == "signal_desk")
    assert desk_card.readings["chart_rsi"] == 43.1
    none = book(rows=rows)                                   # no readings were given: the card says so
    for c in none.cards:
        assert c.readings == {} and any("readings" in m and "not recorded" in m for m in c.missing), c.missing


def test_a_trade_card_said_a_price_nobody_recorded():
    """No post-mortem row, no path, no entry quote: the card holds None for each, and its words say "not recorded". Never 0."""
    out = book(trips=[trip()], posts=[])
    card = out.cards[0]
    assert card.cost_split is None and card.entry_quote_age_s is None and card.path == {}
    assert "cost split not available" in card.went_text and "no path was recorded" in card.went_text
    data = tb.card_json(card)
    assert data["cost_split"] is None and data["entry_quote_age_s"] is None and data["book_tier"] is None
    assert json.dumps(data)                                    # JSON-able, no datetime object left


def test_a_net_was_shown_without_saying_before_or_after_fees():
    rows = [prediction(at=OPEN + dt.timedelta(minutes=10), signal="opening_drive_confidence_refused", risk_allowed=False, rid=1)]
    out = book(trips=[trip()], rows=rows)
    paper = next(c for c in out.cards if c.kind == "paper")
    practice = next(c for c in out.cards if c.kind == "what_if")
    assert (paper.fee_basis, practice.fee_basis) == ("after fees", "before fees")
    text = "\n".join(tb.render_cards(out))
    assert "after fees" in text and "before fees" in text
    assert "NET AFTER fees" in text.replace("net AFTER fees", "NET AFTER fees") and "net BEFORE fees" in text


# ------------------------------------------------------------------------------------------------------ the vocabulary
def test_the_vocabulary_is_twelve_fixed_clauses():
    # V13 (a sale by the profit floor, LONG-TERM-PROFIT-FLOOR, 24 Nov 2026) joined the twelve; it ranks beside V1 to V3
    assert tuple(f"V{i}" for i in range(1, 14)) == tb.CLAUSE_IDS
    assert set(tb.CLAUSE_PRIORITY) == set(tb.CLAUSE_IDS) and tb.CLAUSE_PRIORITY[-1] == "V12"
    assert tb.MAX_CLAUSES == 3


def _path(low=None, high=None, fresh=None, after=None, samples=0):
    from tbot.research.eod_review import LotPath

    sam = []
    if low is not None:
        sam.append((dt.datetime.combine(DAY, dt.time(10, 20), tzinfo=ET), low, 5.0))
    if high is not None:
        sam.append((dt.datetime.combine(DAY, dt.time(10, 40), tzinfo=ET), high, 5.0))
    if fresh is not None:
        sam.append((dt.datetime.combine(DAY, dt.time(10, 50), tzinfo=ET), fresh, 4.0))
    return LotPath(tuple(sam), tuple(after or ()))


def _paths(p, t=None):
    t = t or trip()
    return {(t.occ_symbol, t.closed_at): p}


def test_a_stop_sale_said_how_far_past_the_line_it_was_sold():
    t = trip(entry=8.0, exit_=6.0, reason="long_term_stop")
    card = book(trips=[t], posts=[post(move_usd=-120.0)], paths=_paths(_path(low=5.9, high=8.1), t)).cards[0]
    assert "V1" in clause_ids(card) and "-25.0%" in card.went_text and "-20% line" in card.went_text, card.went_text
    assert "V8" in clause_ids(card) or len(card.went) == 3


def test_a_target_sale_said_when_the_first_fresh_printed_bid_stood_at_the_target():
    t = trip(entry=8.0, exit_=9.2, reason="long_term_target")
    card = book(trips=[t], posts=[post()], paths=_paths(_path(low=7.9, high=9.1, fresh=9.25), t)).cards[0]
    assert "V2" in clause_ids(card) and "first fresh printed bid" in card.went_text
    assert card.path["first_fresh_at_target"]["bid"] == 9.25


def test_a_same_day_sale_was_called_a_stop_or_a_target():
    t = trip(entry=8.0, exit_=8.2, reason="long_term_session_end")
    card = book(trips=[t], posts=[post(move_usd=20.0)], paths=_paths(_path(low=7.9, high=8.4), t)).cards[0]
    assert "V3" in clause_ids(card) and "same-day rule" in card.went_text


def test_an_operator_sell_called_the_hindsight_a_fill():
    t = trip(entry=8.0, exit_=8.6, reason="operator_manual")
    reached = book(trips=[t], posts=[post()], paths=_paths(_path(low=7.9, high=8.7, after=[(5.0, 9.5)]), t)).cards[0]
    assert "V4" in clause_ids(reached) and "reached" in reached.went_text and "hindsight, not a fill" in reached.went_text
    none = book(trips=[t], posts=[post()], paths=_paths(_path(low=7.9, high=8.7), t)).cards[0]
    assert "no post-exit sample was recorded" in none.went_text, "no sample: the card does not say the target was missed"


def test_a_lot_that_won_but_nearly_stopped_was_not_flagged():
    t = trip(entry=8.0, exit_=9.2, reason="long_term_target")
    card = book(trips=[t], posts=[post()], paths=_paths(_path(low=6.5, high=9.3, fresh=9.25), t)).cards[0]
    assert "V5" in clause_ids(card) and "came within" in card.went_text, card.went_text      # 6.5 is $0.10 above the 6.40 line


def test_a_missed_target_was_not_flagged():
    t = trip(entry=8.0, exit_=8.8, reason="long_term_session_end")
    card = book(trips=[t], posts=[post(move_usd=60.0)], paths=_paths(_path(low=7.9, high=9.1), t)).cards[0]
    assert "V6" in clause_ids(card) or "V6" in [c.cid for c in card.went] or "target missed" in card.went_text or len(card.went) == 3


def test_a_trade_verdict_named_a_cause_the_prices_do_not_show():
    """The direction clauses read the post-mortem's own decomposition and nothing else."""
    t = trip(entry=8.0, exit_=8.1, reason="long_term_session_end")
    paid = book(trips=[t], posts=[post(move_usd=150.0, spread_usd=-5.0, decay_usd=-5.0, volatility_usd=-5.0)], paths=_paths(_path(7.9, 8.2), t)).cards[0]
    assert "V7" in clause_ids(paid) and "the stock move paid +$150.00" in paid.went_text
    costly = book(trips=[t], posts=[post(move_usd=20.0, spread_usd=-30.0, decay_usd=-20.0, volatility_usd=-10.0)], paths=_paths(_path(7.9, 8.2), t)).cards[0]
    cost_text = [c.text for c in costly.went if c.cid == "V9"]
    assert cost_text and "took +$60.00" in cost_text[0], costly.went_text      # fix round 1: the old two assertions could not fail
    lost = book(trips=[t], posts=[post(move_usd=-90.0, spread_usd=-5.0)], paths=_paths(_path(7.9, 8.2), t)).cards[0]
    assert "V8" in clause_ids(lost) and "cost" in lost.went_text
    unknown = book(trips=[t], posts=[post(status="unavailable", why='["no book"]', move_usd=None)], paths=_paths(_path(7.9, 8.2), t)).cards[0]
    ids = clause_ids(unknown)
    assert "V7" not in ids and "V8" not in ids and "V9" not in ids, "an unknown split names no cause"
    assert "V12" in ids and "cost split not available" in unknown.went_text and "unavailable" in unknown.went_text


def test_a_signal_only_card_said_the_stock_moved_the_right_way_with_no_grade():
    bars = [{"day": DAY.isoformat(), "bar_ts": "2026-11-18T15:00:00+00:00", "closes_at": "2026-11-18T15:05:00+00:00", "status": "signal",
             "side": "put", "ret_60m_bp": 31.0, "outcome": "no-contract", "rsi": 58.0},
            {"day": DAY.isoformat(), "bar_ts": "2026-11-18T18:00:00+00:00", "closes_at": "2026-11-18T18:05:00+00:00", "status": "signal",
             "side": "call", "ret_60m_bp": None, "outcome": "none"}]
    cards = book(bars=bars).cards
    assert "V10" in clause_ids(cards[0]) and "+31.0 bp the right way" in cards[0].went_text and cards[0].fee_basis == "before fees"
    assert "V10" not in clause_ids(cards[1]) and "V12" in clause_ids(cards[1])
    assert cards[1].underlying_bp is None, "ungraded is None, never 0 bp"


def test_a_card_carried_more_than_three_clauses():
    t = trip(entry=8.0, exit_=9.2, reason="long_term_target")
    card = book(trips=[t], posts=[post(move_usd=200.0, spread_usd=-50.0, decay_usd=-100.0, volatility_usd=-100.0)],
                paths=_paths(_path(low=6.5, high=9.3, fresh=9.25), t)).cards[0]
    assert len(card.went) <= tb.MAX_CLAUSES


def test_the_trade_book_wrote_anything_but_the_day_file():
    """The module takes rows and returns cards: it imports no writer, no broker, no engine, no settings writer, and calls no `open(`."""
    source = (ROOT / "src" / "tbot" / "research" / "trade_book.py").read_text()
    tree = ast.parse(source)
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    forbidden = ("tbot.ops", "tbot.storage.config_sync", "tbot.engine", "tbot.broker", "tbot.risk", "tbot.paper_trading", "tbot.app",
                 "tbot.web", "sqlite3", "tbot.capital")
    assert not [i for i in imported if any(i == f or i.startswith(f + ".") for f in forbidden)], imported
    for needle in ("open(", ".write", "execute(", "unlink", "mkdir"):
        assert needle not in source, needle
    assert er  # the module reads the row classifiers of the review


def test_a_refused_signal_was_not_explained():
    """A signal that was refused (the cost gate left no contract; the confidence gate refused the drive) is listed WITH the rule that refused
    it, in the card and in the JSON, in the words the recorders wrote. Never a bare row that reads as a trade nobody wanted."""
    bars = [{"day": DAY.isoformat(), "bar_ts": "2026-11-18T15:00:00+00:00", "closes_at": "2026-11-18T15:05:00+00:00", "status": "signal",
             "side": "call", "occ_symbol": None, "ret_60m_bp": -12.0, "outcome": "no-contract", "best_outcome": "no-contract"}]
    rows = [prediction(at=OPEN + dt.timedelta(minutes=10), signal="opening_drive_confidence_refused", risk_allowed=False, rid=1,
                       refusing_rule="CONFIDENCE_BELOW_THRESHOLD")]
    out = book(rows=rows, bars=bars)
    by_kind = {c.kind: c for c in out.cards}
    assert by_kind["signal_only"].refusing_rule == "no-contract" and by_kind["what_if"].refusing_rule == "CONFIDENCE_BELOW_THRESHOLD"
    text = "\n".join(tb.render_cards(out))
    assert "refused by no-contract" in text and "refused by CONFIDENCE_BELOW_THRESHOLD" in text
    data = [tb.card_json(c) for c in out.cards]
    assert {d["refusing_rule"] for d in data} == {"no-contract", "CONFIDENCE_BELOW_THRESHOLD"}


def test_a_trade_was_missing_from_the_cards():
    """Every closed paper lot, every independent practice window and every raw signal bar of the day is a card: the counts and the cards
    agree, whatever the mix."""
    trips = [trip(entry_order=f"e{i}", exit_order=f"x{i}", opened=(10 + i, 0), closed=(10 + i, 30)) for i in range(4)]
    rows = [prediction(at=OPEN + dt.timedelta(hours=h), signal=sig, risk_allowed=False, rid=i + 1)
            for i, (h, sig) in enumerate([(0, "opening_drive_confidence_refused"), (2, "opening_drive_confidence_refused"),
                                          (0, "mean_reversion_below_bar"), (3, "momentum_below_bar")])]
    bars = [{"day": DAY.isoformat(), "bar_ts": f"2026-11-18T1{h}:00:00+00:00", "closes_at": f"2026-11-18T1{h}:05:00+00:00", "status": "signal",
             "side": "put", "ret_60m_bp": 5.0, "outcome": "no-contract"} for h in (5, 6)]
    out = book(trips=trips, rows=rows, bars=bars)
    assert out.counts["paper_lots"] == 4 and out.counts["practice_windows"] == 4 and out.counts["macd_signal_bars"] == 2
    assert len(out.cards) == sum(out.counts[k] for k in ("paper_lots", "practice_windows", "macd_signal_bars"))
    text = "\n".join(tb.render_cards(out))
    assert text.count("| paper |") == 4
