"""LONG-TERM-PROFIT-FLOOR (24 Nov 2026): every reader of ``long_term_exits.decide`` and of its exit reasons (brief section 5).
Every test is named after the mistake it prevents.

The floor is read by: the parameter-candidate test (a hypothetical ``decide`` beside the real one), the rule loop's replay
(no floor memory: the rung is inert, and the profile says so), the ledger views (found by the ``long_term_`` prefix), the nightly
loop's re-buy cool-off (a different word from its own ``long_term_floor``), the council's rulebook, the trade book's cards and
the page.
"""
from __future__ import annotations

import datetime as dt
import inspect

import pytest

from tbot.learning import parameter_candidates as pc
from tbot.market_calendar import ET
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.research import trade_book as tb
from tbot.risk.exits import ExitReason
from tbot.storage.db import connect, migrate

NOW = dt.datetime(2026, 11, 24, 11, 30, tzinfo=ET)
OPENED = dt.datetime(2026, 11, 24, 10, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 12, 18)
OCC = "TSLA261218C00400000"
# the paper configuration with the floor ON (the shipped default) and the rule the way paper runs; the same-day rung is
# off here only because these fixtures sit at 11:30 and the lot is the same day's: it would not fire anyway
CFG = {"long_term_profit_floor_enabled": True, "long_term_profit_floor_arm": 0.10, "long_term_profit_floor_level": 0.0,
       "long_term_same_day_only": True, "long_term_stop_fraction": 0.20, "long_term_take_profit_fraction": 0.15}


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _context(**kw):
    base = dict(now=NOW, asof=NOW.date(), config=CFG, occ_symbol=OCC, entry_price=9.00, quantity=1, mark=7.10,
                sellable=7.10, opened_at=OPENED, expiry=EXPIRY, printed_bid=7.10, quote_age_s=5.0,
                next_event_date=None, close_before_end_min=20.0, real_exit_reason="long_term_stop")
    base.update(kw)
    return {"long_term_context": pc.LongTermCandidateContext(**base)}


def _call(conn, key, value, **kw):
    pc._long_term_candidate_handler(conn, CFG, NOW, {"key": key, "proposed_value": value}, _context(**kw))
    return conn.execute("SELECT * FROM strategy_parameter_candidate WHERE strategy = 'long_term' AND key = ?",
                        (key,)).fetchall()


def test_the_candidate_test_ignored_the_floor_the_live_lot_ran(conn):
    """The live lot (paid 9.00, armed at 9.95) was sold by the 20% stop at 7.10. A proposed stop of 30% would not stop it,
    but the live strategy would still sell it at the floor: the hypothetical must run the same floor, so the pair differs in
    the proposed key and in nothing else. Without ``floor_peak`` the hypothetical HELD and recorded nothing, which read as
    'a looser stop would have avoided the loss'."""
    rows = _call(conn, "long_term_stop_fraction", 0.30, floor_peak=9.95)
    assert len(rows) == 1, "the hypothetical did not run the floor the live lot ran"
    row = rows[0]
    assert row["status"] == "resolved" and row["resolution"] == "LOSS"
    assert row["pnl_dollars"] == pytest.approx((7.10 - 9.00) * 100.0)


def test_the_candidate_test_invented_a_floor_for_a_lot_with_no_peak(conn):
    """No memory (a restart, a lot with no fresh bid): the hypothetical has no floor, as the live lot has none."""
    assert _call(conn, "long_term_stop_fraction", 0.30, floor_peak=None) == []
    assert _call(conn, "long_term_stop_fraction", 0.30) == [], "a context built without the field is the same as None"


def test_the_candidate_context_did_not_carry_the_floor_peak():
    field = {f.name: f for f in pc.LongTermCandidateContext.__dataclass_fields__.values()}
    assert "floor_peak" in field and field["floor_peak"].default is None


def test_the_candidate_test_gave_a_hypothetical_entry_lot_the_real_lots_peak(monkeypatch):
    """Structural: the exit candidate hands ``decide`` the context's ``floor_peak``; the entry-side resolver, which holds
    HYPOTHETICAL lots (another contract, another price paid, no recorded bid path), never does."""
    src = inspect.getsource(pc._long_term_exit_candidate)
    assert "floor_peak=context.floor_peak" in src
    assert "floor_peak" not in inspect.getsource(pc._resolve_long_term_candidates)


def test_the_app_built_the_candidate_context_without_the_floor_peak():
    from tbot import app

    src = inspect.getsource(app.Application._build_long_term_candidate_context)
    assert 'floor_peak=exit_snapshot.get("floor_peak")' in src


def test_a_replay_decision_sold_on_the_floor():
    """The rule loop's replay and the research replays have no floor memory: ``long_term_decide_fn`` hands ``decide`` no
    ``floor_peak``, so a lot at the price paid HOLDS there whatever the configuration says."""
    from tbot.research.intraday_exit_replay import long_term_decide_fn

    fn = long_term_decide_fn(config=CFG)
    d = fn(now=NOW, entry_price=9.00, mark=9.00, sellable=9.00, opened_at=OPENED, expiry=EXPIRY, printed_bid=9.00,
           quote_age_s=5.0)
    assert d.reason is ExitReason.HOLD, d
    import ast
    import textwrap

    calls = [n for n in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(long_term_decide_fn))))
             if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "decide"]
    assert calls and all(k.arg != "floor_peak" for c in calls for k in c.keywords), \
        "the replay handed decide a floor memory it does not have"


def test_a_rule_profile_ran_the_floor_in_the_replay():
    """``interpret.long_term_profile_for`` switches the floor OFF: a rule's exit block is its whole exit, and a replay has no
    floor memory. The frozen configuration the loop builds from ``DEFAULTS`` has the floor ON."""
    from tbot.shadow_learning.rules import interpret
    from tests.test_rule_interpreter import _plan

    plan = _plan("long_term@base")
    assert plan.plain["long_term_profit_floor_enabled"] is True, "the premise: the frozen paper configuration has it ON"
    assert interpret.long_term_profile_for(plan).profit_floor_enabled is False


def test_the_floor_exit_was_not_attributed_to_long_term_by_the_ledger_view(conn):
    """The ledger views find an exit order by the ``long_term_`` prefix of its reason: a floor sale with no post-mortem yet is
    still in ``long_term_fills``."""
    from tests.test_long_term_ledger_views import _order

    lt = "TSLA261204C00420000"
    _order(conn, "lt-buy", {"strategy": "long_term", "carried_by": "long_term"}, occ=lt, qty=1, price=8.00)
    _order(conn, "lt-floor", {"exit": True, "reason": lte.LongTermExitReason.PROFIT_FLOOR.value}, occ=lt, qty=-1,
           price=7.97)
    rows = conn.execute("SELECT order_id, leg FROM long_term_fills ORDER BY order_id").fetchall()
    assert [tuple(r) for r in rows] == [("lt-buy", "entry"), ("lt-floor", "exit")]


def test_the_loop_filed_a_break_even_sale_as_a_profit_sale():
    """The nightly loop already has a ``long_term_floor`` (the ``floor_ride`` rung: +12% arms a floor at +8%, a PROFIT sale
    in its re-buy cool-off). The live floor sells at the price paid and must not share the word, or the loop would file a
    break-even sale as a profit sale."""
    from tbot.shadow_learning.rules.research import replay

    assert "long_term_floor" in replay.PROFIT_COOLOFF_REASONS, "the premise: the loop's own floor is a profit sale"
    assert lte.LongTermExitReason.PROFIT_FLOOR.value not in replay.PROFIT_COOLOFF_REASONS
    assert lte.LongTermExitReason.PROFIT_FLOOR.value != "long_term_floor"


def test_the_rulebook_text_omitted_the_floor():
    from tbot.llm.strategy_rulebooks import STRATEGY_RULEBOOKS

    text = STRATEGY_RULEBOOKS["long_term"]
    assert "long_term_profit_floor_enabled" in text and "price paid" in text, text
    assert len(text) <= 1600, len(text)


def test_the_enumeration_of_long_term_exit_reasons_missed_the_floor():
    assert lte.LongTermExitReason.PROFIT_FLOOR.name == "PROFIT_FLOOR"
    # SESSION_END_STALE joined on 24 Nov 2026 (LONG-TERM-SESSION-END-STALE): the same-day sale struck from the last known bid
    assert len(list(lte.LongTermExitReason)) == 7
    assert lte.LongTermExitReason.SESSION_END_STALE.name == "SESSION_END_STALE"


# ------------------------------------------------------------------------------------------------ the trade book
def _clauses(reason: str, *, entry=7.25, exit_price=7.10, high=7.99, low=7.0):
    clauses, _missing = tb._paper_clauses(
        entry=entry, exit_price=exit_price, reason=reason, path={"high_bid": high, "low_bid": low}, split=None,
        stop=0.15, target=0.15, split_why=None, is_long_term=True)
    return {c.cid: c.text for c in clauses}


def test_a_floor_sale_named_no_cause_in_its_card():
    """The card of a floor sale says that it was one, at what gain, and what the lot had been up to (recorded prices only)."""
    got = _clauses("long_term_profit_floor")
    assert "V13" in got, got
    assert "profit floor" in got["V13"] and "-2.1%" in got["V13"] and "$7.99" in got["V13"] and "+10.2%" in got["V13"], got["V13"]
    assert "V1" not in got and "V3" not in got, "a floor sale is not a stop or a same-day sale"


def test_a_floor_card_said_a_peak_nobody_recorded():
    got = _clauses("long_term_profit_floor", high=None, low=None)
    assert "V13" in got and "not recorded" in got["V13"], got["V13"]
    assert "peak" in got["V13"] and "$7.99" not in got["V13"], "no peak price was invented"


_FLOOR_DETAIL = ("profit floor: the highest fresh printed bid since the fill was $7.99, +10.2% of the $7.25 paid, at or above the "
                 "10% arm; the fresh printed bid ${bid:.2f} is {gain:+.1%}, at or below the {level} floor")


def _floor_card(level_text, bid):
    """The V13 clause of a floor sale whose own recorded exit words (``meta.detail``, handed in as ``sold_detail``) say the level."""
    detail = None if level_text is None else _FLOOR_DETAIL.format(bid=bid, gain=(bid - 7.25) / 7.25, level=level_text)
    clauses, _missing = tb._paper_clauses(
        entry=7.25, exit_price=bid, reason="long_term_profit_floor", path={"high_bid": 7.99, "low_bid": 7.0}, split=None,
        stop=0.15, target=0.15, split_why=None, is_long_term=True, sold_detail=detail)
    return {c.cid: c.text for c in clauses}["V13"]


def test_a_floor_sale_at_five_percent_was_described_as_back_at_the_price_paid():
    """E2 (25 Nov 2026): with the level row 0.05 a floor sale lands at about +5% of the price paid. The card said "came back to its
    price paid", which the prices do not show (the vocabulary rule of the module). The level is read from the sale's own recorded
    exit words, so the card names the level the lot was sold at."""
    text = _floor_card("+5%", 7.60)
    assert "came back to its price paid" not in text, text
    assert "its price paid plus 5%" in text, text
    assert "profit floor" in text and "$7.99" in text and "+10.2%" in text, "the peak and the gain stay in the clause"


def test_a_floor_level_of_five_percent_was_worded_as_five_percent_of_the_price():
    """Review note of E2 (25 Nov 2026). The clause said "fell back to its floor level, +5% of its price paid", which reads as 5% OF the
    price (a price of 0.36 on a 7.25 lot). The level is a gain over the price paid: the clause says "its price paid plus 5%", and a
    sale struck at a level below the price paid, if one were ever recorded, says "minus"."""
    text = _floor_card("+5%", 7.60)
    assert "% of its price paid" not in text, text
    assert "fell back to its floor level, at its price paid plus 5%" in text, text
    assert "fell back to its floor level, at its price paid minus 3%" in _floor_card("-3%", 7.00)
    assert "came back to its price paid" in _floor_card("+0%", 7.20), "the level 0 keeps its words"


def test_a_floor_sale_at_the_price_paid_lost_its_words_when_the_level_was_added():
    """Sales at level 0 (every floor sale of 24 and 25 Nov, before the row) keep their words: the recorded exit words say "+0%"."""
    assert "came back to its price paid" in _floor_card("+0%", 7.20)


def test_a_floor_card_said_a_level_nobody_recorded():
    """An exit whose words do not carry the level (an older order, a detail not stored) is said as "level not recorded": no level is
    guessed, and "its price paid" is not claimed."""
    text = _floor_card(None, 7.20)
    assert "came back to its price paid" not in text and "level was not recorded" in text, text


def test_the_floor_clause_was_dropped_by_the_cap_before_a_cost_clause():
    """V13 ranks beside the other sale-reason clauses (V1 to V3), so the three-clause cap never drops it for a cost clause."""
    assert "V13" in tb.CLAUSE_IDS and tb.CLAUSE_PRIORITY.index("V13") < tb.CLAUSE_PRIORITY.index("V4")
    assert tb.CLAUSE_PRIORITY[-1] == "V12" and set(tb.CLAUSE_PRIORITY) == set(tb.CLAUSE_IDS)
    split = {"move_usd": 20.0, "volatility_usd": 0.0, "decay_usd": -30.0, "spread_usd": -40.0, "venue_fill_usd": 0.0,
             "unexplained_usd": 0.0}
    clauses, _ = tb._paper_clauses(entry=7.25, exit_price=7.10, reason="long_term_profit_floor",
                                   path={"high_bid": 7.99, "low_bid": 7.0}, split=split, stop=0.15, target=0.15,
                                   split_why=None, is_long_term=True)
    kept = tb._cap(list(clauses))
    assert "V13" in {c.cid for c in kept} and len(kept) <= tb.MAX_CLAUSES


def test_a_floor_sale_got_a_clause_it_had_no_input_for():
    """A stop sale is not a floor sale: V13 fires for the floor's own reason only."""
    for reason in ("long_term_stop", "long_term_target", "long_term_session_end", "operator_manual"):
        assert "V13" not in _clauses(reason), reason


# ----------------------------------------------------------------------------------------------------- the page
def test_the_floor_reason_had_no_label_on_the_page():
    import pathlib
    import re

    html = (pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html").read_text()
    block = re.search(r"const EXIT_REASON_LABELS=\{(.*?)\};", html, re.S).group(1)
    assert "long_term_profit_floor:" in block, "the page would show the raw code of the floor's exit reason"
    label = re.search(r"long_term_profit_floor:\s*\"([^\"]+)\"", block).group(1)
    assert "price paid" in label and "%" not in label, "the label must not name a percentage the dial can change"


def test_the_floor_label_said_back_to_its_price_paid():
    """E2 (25 Nov 2026): the page's label of a floor sale said "fell back to its price paid". With the level row at +5% the lot
    fell back to the level, a share of the price paid, not to the price paid; the label names no number and no price."""
    import pathlib
    import re

    html = (pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html").read_text()
    block = re.search(r"const EXIT_REASON_LABELS=\{(.*?)\};", html, re.S).group(1)
    label = re.search(r"long_term_profit_floor:\s*\"([^\"]+)\"", block).group(1)
    assert "fell back to its price paid" not in label, label
    assert "floor level" in label and "price paid" in label, label


def test_the_positions_payload_named_no_floor_trigger():
    """``/api/positions`` serves a long_term lot's floor prices beside its target and stop (display only, no new route): the
    first whole-cent bid that arms the lot and the dearest that sells it, by the rung's own comparisons. Another strategy's
    lot, and a long_term lot while the floor is off, serve ``None``."""
    from tests.test_positions_panel_long_term_lot import HELD, ORDINARY, _client, _row

    row = _row(_client(held=(HELD,), long_term_occs=(HELD,), entry=5.00,
                       config_extra={"long_term_profit_floor_enabled": True}))
    assert row["profit_floor_enabled"] is True
    assert row["profit_floor_arm_price"] == pytest.approx(5.50) and row["profit_floor_price"] == pytest.approx(5.00)
    off = _row(_client(held=(HELD,), long_term_occs=(HELD,), entry=5.00,
                       config_extra={"long_term_profit_floor_enabled": False}))
    assert off["profit_floor_enabled"] is False
    assert off["profit_floor_arm_price"] is None and off["profit_floor_price"] is None
    other = _row(_client(held=(ORDINARY,), long_term_occs=(HELD,), entry=5.00,
                         config_extra={"long_term_profit_floor_enabled": True}))
    assert other["profit_floor_enabled"] is None and other["profit_floor_arm_price"] is None


def test_the_page_drew_no_floor_prices():
    import pathlib

    html = (pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html").read_text()
    assert "p.profit_floor_arm_price" in html and "p.profit_floor_price" in html and "${floorLine}" in html
