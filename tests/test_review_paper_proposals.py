"""DR-LEARN Phase 1 (22 Nov 2026): `long_term` (paper) gets the same analysis and only NAMED PROPOSALS, one mistake at a time.

His words (Eastern time, Sun 22 Nov 2026, from the session transcript): 14:07:58 "this rule applies to all stargtegies"; 14:27:47 "advice on
all" (the fifth question: for `long_term` the review may propose only `long_term_stop_fraction` and `long_term_target_dte`, never apply
one, and list it with the hand `config_sync` command for his one-word yes). Also in force: README rule 7, "paper is never changed by the
review"; rows 20, 46, 49, Q12, VIX and 52 are his.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
from pathlib import Path

from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET
from tbot.research import practice_splits as ps
from tbot.research import rule_review as rr
from tests.eod_review_fixture import make_ledger, seed
from tests.test_apply_shadow_step import AFTER_CLOSE, Runner, _change, _run
from tests.test_daily_review_fix_round_script import FRI, MON, _at, _book

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = {"long_term_stop_fraction": 0.20, "long_term_take_profit_fraction": 0.15, "long_term_target_dte": 28}
DAYS = [dt.date(2026, 11, 19), dt.date(2026, 11, 20), dt.date(2026, 11, 23), dt.date(2026, 11, 24)]


def at(day, hh, mm):
    return dt.datetime.combine(day, dt.time(hh, mm), tzinfo=ET)


def lot(day, slot, *, entry=8.0, exit_=6.0, net=-200.0, occ="TSLA261204C00400000", bids=None, opened_day=None):
    """A lot that opened and closed on ``day`` (``slot`` 0 or 1: two non-overlapping hours). Its bids fall through the one-step-tighter
    stop (-19.2%) before they reach the stop now (-20%): a tighter stop sells it $5 higher."""
    h = 10 + 2 * slot
    path = bids if bids is not None else ((at(day, h, 10), 7.2, 5.0), (at(day, h, 12), 6.45, 5.0), (at(day, h, 14), 6.40, 5.0))
    return ps.LotInput(day, occ, at(opened_day or day, h, 0), at(day, h, 40), entry, exit_, 1, net, tuple(path))


def six_lots():
    return [lot(d, s) for d in DAYS[:3] for s in (0, 1)]


# ------------------------------------------------------------------------------------------------------ the replay
def test_the_replay_sold_off_a_stale_bid():
    path = ((at(DAYS[0], 10, 10), 6.0, 90.0), (at(DAYS[0], 10, 11), 6.0, None), (at(DAYS[0], 10, 12), 6.0, -1.0), (at(DAYS[0], 10, 13), None, 5.0))
    px, reason, when = ps.replay_exit(lot(DAYS[0], 0, bids=path), 0.20, 0.15)
    assert (px, reason, when) == (6.0, "actual", None), "no fresh printed bid: the lot keeps the exit it really had"
    fresh = ((at(DAYS[0], 10, 10), 6.3, 29.9),)
    assert ps.replay_exit(lot(DAYS[0], 0, bids=fresh), 0.20, 0.15)[:2] == (6.3, "stop")
    assert ps.replay_exit(lot(DAYS[0], 0, bids=((at(DAYS[0], 10, 10), 9.2, 5.0),)), 0.20, 0.15)[:2] == (9.2, "target"), \
        "a bid at exactly +15% sells (the edge tolerance)"


def test_a_tighter_stop_was_proposed_on_a_replay_of_hindsight_bids():
    out = {(r.sid, r.move): r for r in ps.evaluate_long_term(six_lots(), SETTINGS, DAYS)}
    r = out[("S10", "tighter")]
    assert r.passed and r.new == 0.192 and r.changed == 6 and r.sessions == 3, r
    assert r.net_with > r.net_now, "net with the change is higher on the replay"
    assert "hindsight" in r.note and "fees not modelled" in r.note
    assert not out[("S10", "looser")].passed


def test_long_term_lots_before_the_19_nov_break_were_pooled_with_the_same_day_lots():
    old = [lot(dt.date(2026, 11, 17), s, opened_day=dt.date(2026, 11, 16)) for s in (0, 1)]
    out = {(r.sid, r.move): r for r in ps.evaluate_long_term([*six_lots()[:3], *old, *[lot(DAYS[3], 0)]], SETTINGS, DAYS)}
    assert out[("S10", "tighter")].changed == 4, "the lots opened on 16 Nov were held overnight: a different strategy, never pooled"


def test_a_split_on_two_lots_proposed_a_paper_change():
    out = {(r.sid, r.move): r for r in ps.evaluate_long_term(six_lots()[:2], SETTINGS, DAYS)}
    assert not out[("S10", "tighter")].passed and "needs 5 on 3" in out[("S10", "tighter")].failed


def test_overlapping_lots_were_counted_as_independent_windows():
    together = [lot(DAYS[0], 0), lot(DAYS[0], 0, occ="TSLA261211C00410000")]
    assert len(ps.lot_windows(together)) == 1, "two lots held at the same time are one window (RD20-1)"


def test_the_dte_split_proposed_a_move_toward_the_losing_bucket():
    far = "TSLA270115C00400000"             # 57 days out on 19 Nov
    near = "TSLA261204C00400000"            # 15 days out
    lots = []
    for d in DAYS[:3]:
        for slot in (0, 1):
            lots.append(lot(d, slot, occ=far, net=-150.0))
            lots.append(lot(d, slot + 2, occ=near, net=40.0))
    out = {(r.sid, r.move): r for r in ps.evaluate_long_term(lots, SETTINGS, DAYS)}
    r = out[("S11", "shorter")]
    assert r.passed and r.key == "long_term_target_dte" and r.new == 26, r
    assert ps.occ_expiry(far) == dt.date(2027, 1, 15) and ps.occ_expiry("junk") is None


# ------------------------------------------------------------------------------------------------------ the proposal
def test_a_paper_proposal_had_no_rollback_line():
    results = ps.evaluate_long_term(six_lots(), SETTINGS, DAYS)
    props = rr.paper_proposals(dt.date(2026, 11, 24), results, lots=6, sessions=3)
    assert [p.key for p in props] == ["long_term_stop_fraction"]
    text = "\n".join(props[0].lines())
    assert "python -m tbot.storage.config_sync --set long_term_stop_fraction=0.2" in text, "the rollback names the old value"
    assert "--set long_term_stop_fraction=0.192" in text and "dry run first" in text and "at the next start of the bot" in text
    assert "[needs your word; one setting at a time; never applied by the review]" in text and props[0].pid == "PP-2026-11-24-1"
    assert "Not a finding" in text and "Replay on the recorded fresh bids" in text


def test_the_worst_case_of_the_replay_was_hidden():
    """A lot that a tighter stop would have sold at -19.4% and that later went on to the target is the replay's worst case."""
    hurt = lot(DAYS[0], 0, bids=((at(DAYS[0], 10, 10), 7.2, 5.0), (at(DAYS[0], 10, 12), 6.45, 5.0), (at(DAYS[0], 10, 20), 9.3, 5.0)))
    results = ps.evaluate_long_term([hurt, *six_lots()[2:]], SETTINGS, DAYS)
    tight = next(r for r in results if r.sid == "S10" and r.move == "tighter")
    assert "would have been stopped at 10:12 ET" in tight.worst and "later reached the target" in tight.worst, tight.worst


def test_a_paper_proposal_claimed_a_finding_on_a_small_sample():
    props = rr.paper_proposals(dt.date(2026, 11, 24), ps.evaluate_long_term(six_lots(), SETTINGS, DAYS), lots=6, sessions=3)
    text = "\n".join(props[0].lines())
    assert "noisy" in text and "under 30 it is insufficient" in text and "6 changed lot" in text and "3 session" in text


def test_a_held_paper_key_was_proposed_again():
    held = ps.LongTermResult("S10", "long_term_take_profit_fraction", "looser", 0.15, 0.158, True, None, 9, 5, 4.0, 5.0)
    cost = ps.LongTermResult("S10", "long_term_max_cost_per_contract", "tighter", 1000, 980, True, None, 9, 5, 4.0, 5.0)
    assert rr.paper_proposals(dt.date(2026, 11, 24), [held, cost], lots=9, sessions=5) == []
    assert set(rr.PAPER_PROPOSAL_KEYS) == {"long_term_stop_fraction", "long_term_target_dte"}
    for key in ("long_term_take_profit_fraction", "long_term_max_cost_per_contract", "long_term_capital_dollars"):
        assert key in rr.PAPER_HELD_KEYS and key not in rr.PAPER_PROPOSAL_KEYS
    assert any("row 46" in v for v in rr.PAPER_HELD_KEYS.values()) and any("Q12" in v for v in rr.PAPER_HELD_KEYS.values())


def test_the_paper_step_function_took_a_denied_key():
    for key in ("long_term_take_profit_fraction", "learning_act_threshold", "long_term_max_fires_per_day", "opening_drive_move_threshold"):
        try:
            ps.paper_step(key, 0.15, "tighter")
        except ValueError:
            continue
        raise AssertionError(f"paper_step gave a value for {key}")
    assert ps.paper_step("long_term_stop_fraction", 0.10, "tighter") is None, "BOUNDS 0.10 to 0.50 are never passed"
    assert ps.paper_step("long_term_stop_fraction", 0.50, "looser") is None


# ------------------------------------------------------------------------------------------------------ never a ledger row, never applied
def _script():
    spec = importlib.util.spec_from_file_location("daily_rule_review_paper", ROOT / "scripts" / "daily_rule_review.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_paper_proposal_was_written_to_the_ledger(tmp_path, monkeypatch, capsys):
    """The script computes the proposal and writes it ONLY in the day file and its JSON: no ledger row, no settings write."""
    root = tmp_path / "data"
    root.mkdir()
    seed(make_ledger(root / "tbot.sqlite3"), lambda conn: None)
    for day in (FRI, MON):
        _book(root, day)
    script = _script()
    monkeypatch.setattr(script, "_long_term_lots", lambda trips, paths, day: six_lots())
    log = root.parent / "fixture.err.log"
    log.write_text("2026-11-18 10:00:00 ET INFO    mirrored 4 local rows to Postgres\n", encoding="utf-8")
    assert script.main(["--data-dir", str(root), "--log", str(log), "--date", FRI.isoformat()], now=_at(FRI, 17, 20)) == 0
    out = json.loads((root / "rules-daily" / f"{FRI}.json").read_text())
    assert [p["key"] for p in out["paper_proposals"]] == ["long_term_stop_fraction"]
    assert out["paper_proposals"][0]["rollback"].endswith("long_term_stop_fraction=0.2")
    text = (root / "rules-daily" / f"{FRI}.md").read_text()
    assert "Paper proposal PP-2026-11-20-1" in text and "held by you" in text
    rows = list(door.read_ledger(root).rows)
    assert not [r for r in rows if r.key.startswith("long_term_")], "a paper proposal became a ledger row"
    assert not (root / "config_cache.json").exists(), "the review wrote a setting"


def test_the_review_applied_a_paper_change(tmp_path, capsys):
    """Even a hand-written ledger row for a paper key is refused by the applier: it takes only shadow keys."""
    for key, strategy in (("long_term_stop_fraction", "long_term"), ("long_term_target_dte", "long_term")):
        root = tmp_path / key
        root.mkdir()
        _change(root, key=key, strategy=strategy, old=0.2, new=0.192, raw=True)
        code, runner, out = _run(root, "2026-11-23-signal_desk-signal_desk_macd_cross_floor-1", runner=Runner(), capsys=capsys)
        assert code == 3 and runner.calls == [], out
        assert "REFUSED" in out
    assert AFTER_CLOSE.year == 2026


def test_a_long_term_proposal_was_applied(tmp_path, monkeypatch, capsys):
    """End to end: a day with a passing paper proposal leaves the settings cache and the ledger exactly as they were, and the one applier
    refuses the proposal's key whatever row names it."""
    root = tmp_path / "data"
    root.mkdir()
    seed(make_ledger(root / "tbot.sqlite3"), lambda conn: None)
    (root / "config_cache.json").write_text(json.dumps({"long_term_stop_fraction": 0.2}))
    for day in (FRI, MON):
        _book(root, day)
    before = (root / "config_cache.json").read_bytes()
    script = _script()
    monkeypatch.setattr(script, "_long_term_lots", lambda trips, paths, day: six_lots())
    log = root.parent / "fixture.err.log"
    log.write_text("2026-11-18 10:00:00 ET INFO    mirrored 4 local rows to Postgres\n", encoding="utf-8")
    assert script.main(["--data-dir", str(root), "--log", str(log), "--date", FRI.isoformat()], now=_at(FRI, 17, 20)) == 0
    assert json.loads((root / "rules-daily" / f"{FRI}.json").read_text())["paper_proposals"], "the proposal exists in the day file"
    assert (root / "config_cache.json").read_bytes() == before, "the review wrote a paper setting"
    assert not [r for r in door.read_ledger(root).rows if "long_term" in r.key or r.strategy == "long_term"]
    _change(root, key="long_term_stop_fraction", strategy="long_term", old=0.2, new=0.192, raw=True, cid="2026-11-23-long_term-stop-1")
    code, runner, out = _run(root, "2026-11-23-long_term-stop-1", runner=Runner(), capsys=capsys)
    assert code == 3 and runner.calls == [] and "REFUSED" in out, out


def test_a_t_with_no_spread_was_written_as_infinity(tmp_path):
    """Six lots that all change by the same $5 have no spread: t is +infinity. The day JSON must stay strict JSON (null, never `Infinity`)."""
    import json

    from tbot.research import rule_review_record as rec

    results = ps.evaluate_long_term(six_lots(), SETTINGS, DAYS)
    tight = next(r for r in results if r.sid == "S10" and r.move == "tighter")
    assert tight.t == float("inf")
    assert rec._finite_or_none(tight.t) is None and rec._finite_or_none(2.34567) == 2.346 and rec._finite_or_none(None) is None
    assert "Infinity" not in json.dumps({"t": rec._finite_or_none(tight.t)})
