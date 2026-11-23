"""DR-LEARN fix round 1 (23 Nov 2026): the findings of the adversarial review (REVIEW-1), one mistake at a time.

His words, Sun 22 Nov 2026, 23:40:52 ET (copied from the session transcript): "dont make any changes doreclty tell me what changes you are
planning to make once i apoiorve go ahead". Reading, said plainly: the review only proposes; nothing is applied before he approves that day's
list (SHOULD-FIX-0). The other findings: his named 44.3 was stepped tighter by a split (SHOULD-FIX-1); MACD/RSI readings inside a degraded
window fed the splits and a signal card inside one was drawn clean (SHOULD-FIX-2); an operator-Sell card counted every sample as one that
reached the target (SHOULD-FIX-3); a target sale exactly at the edge read "no fresh printed bid at the target" (SHOULD-FIX-4); a refused
`long_term` pick read "not recorded" beside its recorded features (SHOULD-FIX-5); the blind spots of SHOULD-FIX-6; and N8 (an unexpected row
stopped the run after a ledger row was written).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET
from tbot.ops import change_ledger as ledger
from tbot.research import eod_review as er
from tbot.research import practice_splits as ps
from tbot.research import rule_review as rr
from tbot.research import rule_review_record as rec
from tbot.research import trade_book as tb
from tests.eod_review_fixture import DAY, OPEN, prediction
from tests.test_apply_shadow_step import AFTER_CLOSE, CID, _change, _run
from tests.test_daily_review_profit_lock import MACD_SETTINGS
from tests.test_review_decide_order import ctx_for, result, today
from tests.test_review_trade_book import _path, _paths, book, post, trip

ROOT = Path(__file__).resolve().parents[1]
HIS_RULE = ("dont make any changes doreclty tell me what changes you are planning to make once i apoiorve go ahead")


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _approve(tmp_path, *ids, words="go ahead", isatty=True, answer="2026-11-23"):
    script = _load("approve_shadow_steps_under_test", "scripts/approve_shadow_steps.py")
    return script.main([*ids, "--words", words, "--data-dir", str(tmp_path)], now=AFTER_CLOSE, isatty=lambda: isatty,
                       ask=lambda prompt: answer)


# ------------------------------------------------------------------------------------------------------ SHOULD-FIX-0: his approval first
def test_a_step_was_applied_before_he_approved_the_list(tmp_path, capsys):
    """A `proposed` row with no approval of his is refused by the applier (the dry run too): nothing is planned, nothing is written. After his
    approval (his terminal, his words, the day typed), the same row is applied and the `planned` event carries his words."""
    _change(tmp_path, approved=False)
    code, runner, out = _run(tmp_path, CID, capsys=capsys)
    assert code == 3 and runner.calls == [], out
    assert "NOT approved" in out and "approve_shadow_steps.py" in out and "23:40:52" in out, out
    assert door.read_ledger(tmp_path).by_id[CID].state == "proposed", "nothing was planned"
    code, runner, out = _run(tmp_path, CID, "--dry-run", capsys=capsys)
    assert code == 3 and runner.calls == [], "a dry run is refused too"
    assert _approve(tmp_path, CID) == 0
    code, runner, out = _run(tmp_path, CID, capsys=capsys)
    assert code == 0 and any("--set" in c for c in runner.calls), out
    row = door.read_ledger(tmp_path).by_id[CID]
    assert row.state == "written"
    planned = next(e for e in row.events if e.event == "planned")
    assert planned.detail["approved_words"] == "go ahead"


def test_the_approval_was_written_without_his_terminal(tmp_path, capsys):
    """A session (no terminal) cannot write his approval."""
    _change(tmp_path, approved=False)
    assert _approve(tmp_path, CID, isatty=False) == 3
    assert "needs his terminal" in capsys.readouterr().out
    assert ledger.approval_of(door.read_ledger(tmp_path).by_id[CID]) is None


def test_an_approval_was_written_with_no_words_or_a_wrong_confirmation(tmp_path, capsys):
    _change(tmp_path, approved=False)
    assert _approve(tmp_path, CID, words="   ") == 2, "no words of his, no approval"
    assert _approve(tmp_path, CID, answer="yes") == 3, "the confirmation is the day of the list, typed"
    assert ledger.approval_of(door.read_ledger(tmp_path).by_id[CID]) is None
    with pytest.raises(ledger.LedgerError):
        ledger.append_approval(tmp_path, CID, AFTER_CLOSE, words="", list_day="2026-11-23")


def test_an_approval_named_a_row_that_was_not_a_proposed_step(tmp_path, capsys):
    _change(tmp_path, kind="retro", cid="retro-1")
    assert _approve(tmp_path, "retro-1") == 3, "a retro row records a change he made; it is not a step to approve"
    _change(tmp_path, approved=False)
    other = "2026-11-24-signal_desk-signal_desk_macd_cross_floor-1"
    change = {"change_id": other, "kind": "setting", "strategy": "signal_desk", "key": "signal_desk_macd_cross_floor", "old": 0.2,
              "new": 0.214, "intent": "looser", "reason": "t", "expected_effect": "t", "rollback": "t", "proposed_at": AFTER_CLOSE,
              "by": "daily_rule_review", "day": "2026-11-24"}
    ledger.append_change(tmp_path, change)
    assert _approve(tmp_path, CID, other) == 3, "one day's list at a time"
    assert _approve(tmp_path, "no-such-id") == 2
    read = door.read_ledger(tmp_path)
    assert all(ledger.approval_of(r) is None for r in read.rows)


def test_an_approval_made_the_bot_side_door_complain(tmp_path):
    """The approval is a `note` event: the bot-loaded read door folds it with no complaint and the state stays `proposed` (a new event
    name would be a line the door cannot read)."""
    _change(tmp_path)
    read = door.read_ledger(tmp_path)
    row = read.by_id[CID]
    assert read.complaint is None and read.bad_lines == 0
    assert row.state == "proposed" and ledger.approval_of(row) is not None
    assert "approved" not in door.EVENTS, "no new event name in the bot-loaded door"
    verdict_only = [e for e in row.events if e.event == "note"]
    assert verdict_only and verdict_only[0].detail["words"] == "go ahead"


def test_a_verdict_or_another_note_was_read_as_his_approval(tmp_path):
    _change(tmp_path, approved=False)
    ledger.append_event(tmp_path, CID, "note", AFTER_CLOSE, {"note": "something else", "words": "x"})
    ledger.append_event(tmp_path, CID, "note", AFTER_CLOSE, {"note": "approved", "approved": True, "words": ""})
    ledger.append_event(tmp_path, CID, "verdict", AFTER_CLOSE, {"verdict": "worked", "approved": True, "words": "x", "note": "approved"})
    assert ledger.approval_of(door.read_ledger(tmp_path).by_id[CID]) is None


def test_the_readme_and_the_skill_told_the_session_to_apply_without_his_approval():
    readme = " ".join((ROOT / "docs" / "rules-daily" / "README.md").read_text().split())
    skill = " ".join((ROOT / "hunks" / "daily-review-SKILL.md").read_text().split())
    record = " ".join((ROOT / "src" / "tbot" / "research" / "rule_review_record.py").read_text().split())
    for text in (readme, skill):
        assert HIS_RULE in text and "23:40:52" in text, "his words, verbatim, with their time"
        assert "approve_shadow_steps.py" in text
    assert "nothing is applied before he approves that day's list" in readme
    assert "Propose the day's list to him and stop" in readme
    assert "then the change is applied with `config_sync --set` (dry run first)" not in readme, "the old rule 5 sentence"
    assert "Apply NOTHING before his go-ahead for that list" in skill
    assert "what was proposed and applied" not in skill, "the old step 7"
    assert "Not applied until he approves this day's list" in record
    assert "Applied only by `scripts/apply_shadow_step.py <change id>` (one writer)" not in record
    for text in (readme, skill):
        assert "`shadow_auto_promotion_enabled` false" in text


def test_the_day_file_said_a_proposed_step_was_applied_by_the_one_writer_alone():
    step = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(result()))
    assert isinstance(step, rr.StepProposal)
    text = " ".join(rec._step_text(step))
    assert "Not applied until he approves this day's list" in text and "approve_shadow_steps.py" in text


# ------------------------------------------------------------------------------------------------------ SHOULD-FIX-1: his 44.3, both ways
def _named_rows(tmp_path):
    seeds = [s for s in rr.SEED_CHANGES if s["key"] == "macd_rsi_rsi_low" and s["new"] == 44.3]
    assert seeds and all(s["evidence"].get("named_by_him") is True for s in seeds)
    for seed in seeds:
        ledger.append_change(tmp_path, seed)
        for event in ("planned", "written", "live"):
            ledger.append_event(tmp_path, seed["change_id"], event, seed["proposed_at"])
    return list(door.read_ledger(tmp_path).rows)


def test_the_review_stepped_his_named_value_tighter(tmp_path):
    """His 44.3 (line 12, 21 Nov 2026, 19:00:26 ET) is never stepped in EITHER direction: a passing S2 tighter split (44.3 -> 43.6) gives no
    step, and the reason says so."""
    rows = _named_rows(tmp_path)
    settings = MACD_SETTINGS | {"macd_rsi_rsi_low": 44.3}
    new = er.next_value("macd_rsi_rsi_low", 44.3, "tighter")
    assert new == 43.6
    tighter = result("S2", "tighter", old=44.3, new=new, reach=3)
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(tighter, rows=rows, settings=settings))
    assert isinstance(out, rr.NoStep), out
    assert any("either direction" in b for b in out.blocked), out.blocked
    looser = result("S2", "looser", old=44.3, new=45.0, reach=3)
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(looser, rows=rows, settings=settings))
    assert isinstance(out, rr.NoStep) and any("either direction" in b for b in out.blocked), out


def test_a_losing_streak_or_a_no_trade_day_stepped_his_named_value(tmp_path):
    """Every way a step is chosen passes `_why_not_this_key`: both directions of his named key are refused there."""
    rows = _named_rows(tmp_path)
    ctx = ctx_for(rows=rows, settings=MACD_SETTINGS | {"macd_rsi_rsi_low": 44.3})
    cond = rr.Condition("x", "x", 3, ("macd_rsi_rsi_low",), {"macd_rsi_rsi_low": 3})
    for direction in ("looser", "tighter"):
        why = rr._why_not_this_key("macd_rsi", "macd_rsi_rsi_low", direction, cond, ctx, set(), [r for r in rows if r.strategy == "macd_rsi"])
        assert why is not None and "either direction" in why, (direction, why)
    other = rr._why_not_this_key("macd_rsi", "macd_rsi_rsi_high", "tighter", cond, ctx, set(), [])
    assert other is None or "either direction" not in other, "a key he did not name is not blocked by this rule"


# ------------------------------------------------------------------------------------------------------ SHOULD-FIX-2: degraded readings
class _Window:
    def __init__(self, start, end):
        self.start, self.end = start, end

    def covers(self, when):
        return self.start <= when < self.end


def _bar(day: dt.date, minute: int, **kw):
    ts = dt.datetime.combine(day, dt.time(9, 30), tzinfo=ET) + dt.timedelta(minutes=minute)
    base = {"day": day.isoformat(), "bar_ts": ts.astimezone(dt.UTC).isoformat(),
            "closes_at": (ts + dt.timedelta(minutes=5)).astimezone(dt.UTC).isoformat(), "status": "no-signal", "rsi": 50.0,
            "hist": 0.1, "hist_prev": 0.05, "adx": 20.0, "close": 400.0}
    return base | kw


def test_a_split_read_a_macd_reading_inside_a_degraded_window():
    """A window covers 10:00 to 11:00 ET of one CLEAN session: the readings of those bars are not in the split inputs; the session's other
    bars and the other session's bars are."""
    d1, d2 = dt.date(2026, 11, 19), dt.date(2026, 11, 20)
    bars = [_bar(d, m) for d in (d1, d2) for m in range(5, 360, 5)]
    start = dt.datetime.combine(d1, dt.time(10, 0), tzinfo=ET)
    window = _Window(start, start + dt.timedelta(hours=1))
    inputs = rr.build_split_inputs([], (d1, d2), [window], move_features={}, desk_readings={}, macd_readings=bars)
    kept = {(b["day"], b["bar_ts"]) for b in inputs.macd_bars}
    inside = [b for b in bars if er.reading_in_windows(b, [window])]
    assert inside and len(inside) >= 12, len(inside)
    assert not any((b["day"], b["bar_ts"]) in kept for b in inside), "a reading inside a degraded window fed the splits"
    assert len(kept) == len(bars) - len(inside), "the session's other bars and the other session stay"
    assert sum(1 for b in inputs.macd_bars if b["day"] == d2.isoformat()) == sum(1 for b in bars if b["day"] == d2.isoformat())


def test_a_signal_bar_inside_a_degraded_window_was_drawn_as_a_clean_card():
    start = dt.datetime.combine(DAY, dt.time(10, 0), tzinfo=ET)
    window = _Window(start, start + dt.timedelta(hours=1))
    inside = _bar(DAY, 40, status="signal", side="call", ret_60m_bp=5.0, outcome="no-contract")
    outside = _bar(DAY, 200, status="signal", side="put", ret_60m_bp=5.0, outcome="no-contract")
    cards = sorted(book(bars=[inside, outside], windows=[window]).cards, key=lambda c: c.entered_at)
    assert [c.degraded for c in cards] == [True, False], "a degraded row is listed and marked, never dropped"
    text = "\n".join(tb.render_cards(book(bars=[inside], windows=[window])))
    assert "DEGRADED" in text


def test_a_degraded_reading_counted_as_a_reach_for_the_desk(tmp_path):
    """The script leaves a reading inside a window out of the desk's RSI reach of the day (the same helper)."""
    start = dt.datetime.combine(DAY, dt.time(10, 0), tzinfo=ET)
    assert er.reading_in_windows(_bar(DAY, 40), [_Window(start, start + dt.timedelta(hours=1))])
    assert not er.reading_in_windows(_bar(DAY, 200), [_Window(start, start + dt.timedelta(hours=1))])
    assert not er.reading_in_windows({"day": DAY.isoformat()}, [_Window(start, start + dt.timedelta(hours=1))]), "no stamp: not placed"
    source = (ROOT / "scripts" / "daily_rule_review.py").read_text()
    assert "and not er.reading_in_windows(b, windows)]" in source


# ------------------------------------------------------------------------------------------------------ SHOULD-FIX-3 and 4: the sentences
def test_an_operator_sell_card_said_every_sample_reached_the_target():
    """120 samples after the sale, 65 at or above the target level: the card says 65 of 120, never 120."""
    t = trip(entry=10.0, exit_=10.6, reason="operator_manual")
    after = [(float(i), 11.6 if i < 65 else 11.0) for i in range(120)]          # the level is 10.0 x 1.15 = 11.50
    card = book(trips=[t], posts=[post()], paths=_paths(_path(low=9.9, high=10.7, after=after), t)).cards[0]
    assert "reached the target level in 65 of 120 sample(s)" in card.went_text, card.went_text
    assert card.path["after_at_target"] == 65 and card.path["after_samples"] == 120
    none = book(trips=[t], posts=[post()], paths=_paths(_path(low=9.9, high=10.7, after=[(1.0, 11.0), (2.0, 11.2)]), t)).cards[0]
    assert "did not reach the target level in any of 2 sample(s)" in none.went_text, none.went_text


def test_a_target_sale_exactly_at_the_edge_had_no_fresh_bid_at_the_target():
    """8.00 paid, a fresh bid of 9.20 is +15% to within the exits' tolerance (0.1499999999999999 in floating point)."""
    assert (9.20 - 8.00) / 8.00 < 0.15, "the float error this test is about"
    t = trip(entry=8.0, exit_=9.2, reason="long_term_target")
    card = book(trips=[t], posts=[post()], paths=_paths(_path(low=7.9, high=9.1, fresh=9.20), t)).cards[0]
    assert card.path.get("first_fresh_at_target", {}).get("bid") == 9.20, card.path
    assert "first fresh printed bid at the target $9.20" in card.went_text, card.went_text
    assert tb.EDGE_TOLERANCE == ps.EDGE_TOLERANCE
    from tbot.paper_trading.risk import long_term_exits

    assert tb.EDGE_TOLERANCE == long_term_exits.EDGE_TOLERANCE


# ------------------------------------------------------------------------------------------------------ SHOULD-FIX-5: long_term what-ifs
def test_a_refused_long_term_pick_said_not_recorded_beside_its_recorded_features():
    at = OPEN + dt.timedelta(minutes=30)
    rows = [prediction(at=at, signal="long_term", risk_allowed=False, refusing_rule="R6", rid=1, table="long_term_prediction")]
    feats = [{"cycle_at": (at + dt.timedelta(seconds=1)).astimezone(dt.UTC).isoformat(), "occ_symbol": "TSLA261204C00400000",
              "direction": "up", "dte": 16, "target_dte": 28, "delta": 0.31, "cost": 130.0, "spread_fraction": 0.15, "fires_today": 2,
              "why": "a reason", "quote_age_s": 4.0}]
    out = tb.build_cards(DAY, trips=[], postmortems=[], lot_paths={}, rows=rows, features=None, macd_bars=[], desk_readings=None,
                         long_term_features=feats, settings={"learning_act_threshold": 0.33})
    card = next(c for c in out.cards if c.strategy == "long_term")
    assert card.readings["direction"] == "up" and card.readings["delta"] == 0.31 and card.readings["why"] == "a reason"
    assert not any("readings" in m for m in card.missing), card.missing
    unread = tb.build_cards(DAY, trips=[], postmortems=[], lot_paths={}, rows=rows, features=None, macd_bars=[], desk_readings=None,
                            long_term_features=None, settings={"learning_act_threshold": 0.33})
    card = next(c for c in unread.cards if c.strategy == "long_term")
    assert card.readings == {} and any("could not be read" in m for m in card.missing), card.missing
    assert "not read" in "\n".join(tb.render_cards(unread)), "the Why-in column says not read, not 'not recorded'"
    absent = tb.build_cards(DAY, trips=[], postmortems=[], lot_paths={}, rows=rows, features=None, macd_bars=[], desk_readings=None,
                            long_term_features=[], settings={"learning_act_threshold": 0.33})
    card = next(c for c in absent.cards if c.strategy == "long_term")
    assert any("not recorded" in m for m in card.missing), "a read table with no row for the pick: not recorded, said"


# ------------------------------------------------------------------------------------------------------ SHOULD-FIX-6: the blind spots
def test_a_failed_split_that_carried_a_new_value_gave_a_step():
    """In real output a failed split carries its old and new values ("S2 tighter 44.3 -> 43.6 ... -> no"): `passed` is the only guard."""
    failed = result("S2", "tighter", passed=False, failed="only 4 window(s)")
    assert failed.new is not None and failed.old is not None
    out = rr.decide("macd_rsi", today=today(), conditions=[], ctx=ctx_for(failed))
    assert isinstance(out, rr.NoStep), out
    traded = rr.decide("macd_rsi", today=today(traded=True), conditions=[], ctx=ctx_for(failed))
    assert isinstance(traded, rr.NoStep), traded


def test_the_script_fed_degraded_sessions_and_old_lots_to_the_splits(tmp_path, capsys, monkeypatch):
    """Through the script: a session with a degraded window over most of it is not in the split look-back, the trade book is given the
    windows, and no `long_term` lot from before the 19 Nov break reaches the replay."""
    from tests.eod_review_fixture import make_ledger, seed
    from tests.test_daily_review_fix_round_script import FRI, MON, TUE, _at, _book

    root = tmp_path / "data"
    root.mkdir()
    seed(make_ledger(root / "tbot.sqlite3"), lambda conn: None)
    for day in (FRI, MON, TUE):
        _book(root, day)
    script = _load("daily_rule_review_fix_round1", "scripts/daily_rule_review.py")
    bad = er.UnusableWindow(_at(MON, 9, 30), _at(MON, 15, 30), "test")
    monkeypatch.setattr(script, "all_degraded_windows", lambda conn: [bad])
    seen: dict = {}
    real_inputs, real_cards, real_lt = rr.build_split_inputs, tb.build_cards, ps.evaluate_long_term

    def spy_inputs(history, days, windows, **kw):
        seen["days"], seen["split_windows"] = tuple(days), list(windows)
        return real_inputs(history, days, windows, **kw)

    def spy_cards(day, **kw):
        seen["book_windows"] = list(kw.get("windows") or ())
        return real_cards(day, **kw)

    def spy_lt(lots, settings, days):
        seen["lots"] = list(lots)
        return real_lt(lots, settings, days)

    monkeypatch.setattr(rr, "build_split_inputs", spy_inputs)
    monkeypatch.setattr(tb, "build_cards", spy_cards)
    monkeypatch.setattr(ps, "evaluate_long_term", spy_lt)
    log = tmp_path / "bot.err.log"
    log.write_text("2026-11-18 10:00:00 ET INFO    mirrored 4 local rows to Postgres\n", encoding="utf-8")
    code = script.main(["--data-dir", str(root), "--log", str(log), "--date", TUE.isoformat(), "--no-propose"], now=_at(TUE, 17, 20))
    assert code == 0, capsys.readouterr().out
    assert MON not in seen["days"] and TUE in seen["days"], seen["days"]
    assert bad in seen["split_windows"] and bad in seen["book_windows"], "the windows reach the splits and the trade book"
    old = trip(entry=8.0, exit_=9.2, opened=(10, 0), closed=(11, 0))          # 18 Nov: before the break
    assert old.closed_on < ps.LONG_TERM_BREAK
    assert script._long_term_lots([old], None, TUE) == [], "a lot closed before the 19 Nov break is another strategy, never replayed"
    later = dataclasses.replace(old, opened_at=_at(MON, 10, 0), closed_at=_at(MON, 11, 0))
    assert [lot.day for lot in script._long_term_lots([old, later], None, TUE)] == [MON]
    assert all(lot.day >= ps.LONG_TERM_BREAK for lot in seen.get("lots", ())), "the script's own run fed no old lot"


def _lot(day: dt.date, bids: list[tuple[float, float]], *, entry=10.0, exit_=10.0, hour=10):
    opened = dt.datetime.combine(day, dt.time(hour, 0), tzinfo=ET)
    samples = tuple((opened + dt.timedelta(minutes=m), bid, 5.0) for m, bid in bids)
    return ps.LotInput(day, "TSLA261218C00400000", opened, opened + dt.timedelta(hours=1), entry, exit_, 1, (exit_ - entry) * 100.0, samples)


def test_the_paired_replay_counted_a_lot_whose_result_did_not_change():
    """S10 counts only the lots whose replay result CHANGES at the new stop."""
    stop, target = 0.20, 0.15
    new = ps.paper_step("long_term_stop_fraction", stop, "tighter")
    assert new is not None and new < stop
    cross = 10.0 * (1.0 - (stop + new) / 2.0)                     # below the tighter line, above the current one
    days = [dt.date(2026, 11, 19), dt.date(2026, 11, 20), dt.date(2026, 11, 23)]
    lots = [_lot(days[0], [(10, cross)], hour=10)] + [_lot(d, [(10, 10.2), (20, 10.4)], hour=h) for d in days for h in (12, 14)]
    settings = {"long_term_stop_fraction": stop, "long_term_take_profit_fraction": target, "long_term_target_dte": 28}
    s10 = next(r for r in ps.evaluate_long_term(lots, settings, days) if r.sid == "S10" and r.move == "tighter")
    assert s10.changed == 1 and s10.n == 1, s10


def test_the_paired_replay_passed_with_no_t():
    """Six changed lots on three sessions, each session's mean above zero (leave-one-out and the halves hold) but far too noisy: t < 2."""
    days = [dt.date(2026, 11, 19), dt.date(2026, 11, 20), dt.date(2026, 11, 23)]
    diffs = [(d, v) for d in days for v in (50.0, -45.0)]
    failed, mean, t = ps._paired(diffs, days)
    assert mean is not None and mean > 0 and t is not None and t < 2.0, "the brief's T_STAR is 2.0"
    assert failed is not None and "t =" in failed, failed


def test_the_lot_path_counted_bids_after_the_sale_as_held():
    """`load_lot_paths`: a sample inside the hold is the held path; a sample after the sale (10:30:30, inside the read's one minute of margin
    after the close) is not; a post-exit sample is kept only within 120 s of the sale's own close."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE position_price_snapshot (occ_symbol TEXT, cycle_at TEXT, bid REAL, quote_age_s REAL)")
    conn.execute("CREATE TABLE post_exit_price_trace (occ_symbol TEXT, closed_at TEXT, minutes_since_exit REAL, bid REAL)")
    t = trip(entry=8.0, exit_=9.2, opened=(10, 0), closed=(10, 30))
    iso = lambda h, m, s=0: dt.datetime.combine(DAY, dt.time(h, m, s), tzinfo=ET).astimezone(dt.UTC).isoformat()  # noqa: E731
    for when, bid in ((iso(10, 0), 8.0), (iso(10, 10), 8.5), (iso(10, 30), 9.2), (iso(10, 30, 30), 9.9), (iso(10, 45), 10.5)):
        conn.execute("INSERT INTO position_price_snapshot VALUES (?, ?, ?, 4.0)", (t.occ_symbol, when, bid))
    conn.execute("INSERT INTO post_exit_price_trace VALUES (?, ?, 5, 9.6)", (t.occ_symbol, iso(10, 30)))
    conn.execute("INSERT INTO post_exit_price_trace VALUES (?, ?, 5, 7.0)", (t.occ_symbol, iso(10, 33)))
    paths = er.load_lot_paths(conn, [t])
    path = paths[(t.occ_symbol, t.closed_at)]
    assert [bid for _at, bid, _age in path.samples] == [8.0, 8.5, 9.2], "a bid after the sale is never the held path"
    assert path.after == ((5.0, 9.6),), "a post-exit row more than 120 s from the sale is another lot's"
    assert er.load_lot_paths(conn, None) is None and er.load_lot_paths(conn, []) == {}


def test_the_costs_larger_than_the_move_clause_was_never_written():
    t = trip(entry=8.0, exit_=8.1, reason="long_term_session_end")
    costly = book(trips=[t], posts=[post(move_usd=20.0, spread_usd=-30.0, decay_usd=-20.0, volatility_usd=-10.0)],
                  paths=_paths(_path(7.9, 8.2), t)).cards[0]
    text = next(c.text for c in costly.went if c.cid == "V9")
    assert "took +$60.00" in text and "the move paid +$20.00" in text, text


def test_the_practice_cost_clause_and_its_not_recorded_were_never_written():
    rows = [prediction(at=OPEN + dt.timedelta(minutes=10), signal="opening_drive_confidence_refused", risk_allowed=False, rid=1)]
    card = book(rows=rows).cards[0]
    v11 = next(c.text for c in card.went if c.cid == "V11")
    assert "entry spread 15% of the ask" in v11 and "the premium fell 23% in 1 h" in v11, v11
    v12 = next(c.text for c in card.went if c.cid == "V12")
    assert "the readings it went in on were not recorded" in v12, v12


# ------------------------------------------------------------------------------------------------------ N8: the run is not stopped
def test_an_unexpected_row_stopped_the_run_after_a_ledger_row_was_written(tmp_path, capsys, monkeypatch):
    """The split list, the trade book and the long_term replay raising do not stop the run: the day file is written and says what failed."""
    from tests.eod_review_fixture import make_ledger, seed
    from tests.test_daily_review_fix_round_script import FRI, MON, TUE, _at, _book

    root = tmp_path / "data"
    root.mkdir()
    seed(make_ledger(root / "tbot.sqlite3"), lambda conn: None)
    for day in (FRI, MON, TUE):
        _book(root, day)
    script = _load("daily_rule_review_n8", "scripts/daily_rule_review.py")

    def boom(*a, **k):
        raise TypeError("an unexpected row")

    monkeypatch.setattr(rr, "build_split_inputs", boom)
    monkeypatch.setattr(tb, "build_cards", boom)
    monkeypatch.setattr(ps, "evaluate_long_term", boom)
    monkeypatch.setattr(rr, "paper_proposals", boom)
    log = tmp_path / "bot.err.log"
    log.write_text("2026-11-18 10:00:00 ET INFO    mirrored 4 local rows to Postgres\n", encoding="utf-8")
    code = script.main(["--data-dir", str(root), "--log", str(log), "--date", TUE.isoformat(), "--no-propose"], now=_at(TUE, 17, 20))
    assert code == 0, capsys.readouterr().out
    text = (root / "rules-daily" / f"{TUE}.md").read_text()
    assert "the inputs of the fixed split list could not be built (TypeError" in text
    assert "the trade book could not be built (TypeError" in text
    assert "the long_term replay could not be computed (TypeError" in text
    data = json.loads((root / "rules-daily" / f"{TUE}.json").read_text())
    assert data["trades"] is None and data["paper_proposals"] == []
