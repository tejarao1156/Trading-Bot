"""A mid-session set of API answers for the UI-7 tests that need a whole page.

The base is the OLD API's routes, captured read-only after the close
(``tests/fixtures/dashboard_api_pre_ui7.json``: real shapes, real ids). On top of
it goes a SYNTHETIC mid-session overlay: a fresh chain, two open positions, a
long candidates list, a signal-desk line, a calendar warning, refusals with
today's count, an orphan classification and a shadow record. No mid-session row
shape has been recorded from the live bot (it was flat and closed when UI-7 was
designed), so every overlay key is one the current API handlers serve, in the
shape they serve it -- and the file says so, here and in the tests that use it.
"""
from __future__ import annotations

from tbot.research.pnl_summary import METHOD_SENTENCE
from tests import rule_loop_support as RL
from tests.ev2_support import event_study_missing
from tests.ui2b_support import cost_alt_missing, exit_arms_off, switches_payload
from tests.ui7_support import (
    load_pre_ui7_fixture,
    market,
    now_et,
    position,
    potential,
    potential_row,
    status,
)


def shadow_payload(*, n_holds: int = 31, wins: int = 12, **extra) -> dict:
    """A `/api/shadow` body as `_shadow_payload` serves it (synthetic numbers)."""
    enough = n_holds >= 30
    return {
        "available": True, "note": None, "hold_hours": 2.0, "flatten_at": "15:40 ET",
        "provenance": "modelled from the recorded option chain, before fees; not "
                      "fills, and not any venue's",
        "definition": "What the bot's top 5 ranked picks would have done if bought "
                      "at their limit price and sold at the bid when the 2.0-hour "
                      "hold ends, or at 15:40 ET if that comes first, because the "
                      "bot never holds into the close.",
        "floor": 30, "computed_at": now_et(seconds=20), "computed_age_s": 20.0,
        "last_recorded_at": now_et(hours=4.6), "last_recorded_age_s": 16560.0,
        "waiting": 2, "due": 0, "overdue": 0, "undatable": 0, "grace_hours": 4.0,
        "refused_by_risk": 3, "excluded_rows": 1, "excluded_windows": 1,
        "searched_for": "the desk could not exit",
        "by_signal": [{
            "signal": "opening_drive", "label": "opening_drive", "n": 174,
            "effective_n": n_holds, "sessions": 3,
            "verdict": "measured" if enough else "insufficient",
            "independent_wins": wins if enough else None,
            "win_rate": wins / n_holds if enough else None,
            "interval": [0.23, 0.57] if enough else None,
            "unknown": 2, "excluded_degraded": 3, "undated": 0,
            "last_graded_at": now_et(hours=4.7), "last_graded_age_s": 16900.0}],
        **extra,
    }


DESK_LINE = ("signal desk: conviction: up 0.31 (<0.40); conviction_inverted: no view; "
             "momentum: off; momentum_inverted: off; mean_reversion: up 0.44 (held: "
             "re-fire waits 30 min); mean_reversion_inverted: no view; "
             "macd_cross: up 0.44; macd_cross_inverted: no view; "
             "negative_gamma: no view; negative_gamma_inverted: no view")


def _unentity(value):
    """Replace the HTML entities the FEEDS put in headlines (`I&#39;ll`) with the
    characters they stand for, recursively. That is upstream data, not the page:
    the page escapes a headline exactly once, so a literal `&#39;` in the data
    prints as `&#39;` -- correct for the string it was given, and noise for a test
    that asserts "no markup printed as text". (Decoding entities in ingestion is a
    separate matter and out of this group's files.)"""
    if isinstance(value, str):
        return value.replace("&#39;", "'").replace("&amp;", "&").replace("&quot;", '"')
    if isinstance(value, list):
        return [_unentity(v) for v in value]
    if isinstance(value, dict):
        return {k: _unentity(v) for k, v in value.items()}
    return value


def in_session_routes(*, potential_rows: int = 30) -> dict:
    r = load_pre_ui7_fixture()
    r["/api/news"] = _unentity(r["/api/news"])
    r["/api/status"] = status(level="L4", profile="paper", cycles=168,
                              capital=1000.0, symbol="TSLA",
                              drawdown_halt_fraction=0.8,
                              kill_switch_daily_loss_fraction=0.5)
    r["/api/market"] = {**r["/api/market"], **market(chain_age_s=6.0)}
    r["/api/quote"] = {"available": True, "symbol": "TSLA", "close": 357.45,
                       "session": "open", "extended": None,
                       "regular_session_now": True}
    r["/api/account"] = {
        **r["/api/account"], "open_positions": 2,
        "fee_basis": {"basis": "venue_measured", "measured": True,
                      "label": "venue rate, inferred", "note": "n"},
        "realised_by_venue": [
            {"venue": "webull", "trips": 36, "net": -35.85, "gross": -32.0,
             "fees": 3.85, "simulated": False, "cross_venue": False, "counted": True},
            {"venue": "simulator", "trips": 1, "net": -65.08, "gross": -65.0,
             "fees": 0.08, "simulated": True, "cross_venue": False, "counted": False}],
        "mandate_basis": {
            "real_desk": True, "counts": "real_venue_fills_only",
            "not_counted": {"fills": 5, "round_trips": 1, "net": -65.08,
                            "cross_venue_sells": 3,
                            "real_fills_without_counted_lot": 0},
            "shift": {"cash": 65.08, "reserve": 65.08, "float_equity": 0.0},
            "as_of": now_et(hours=2)}}
    r["/api/positions"] = [position(),
                           position("TSLA261002C00360000", dte=4, mark=None)]
    kinds = ("HELD", "BUYING", "CLOSE", "WAITING")
    rows = [potential_row(f"TSLA2610{9 + i // 8:02d}C00{360 + i:03d}000",
                          state=kinds[i] if i < 4 else "WAITING",
                          confidence=0.31 if i % 3 == 0 else None, dte=4 + i // 8)
            for i in range(potential_rows)]
    r["/api/potential"] = potential(
        rows, cycle_at=r["/api/status"]["view"]["cycle_at"],
        counts={"HELD": 1, "BUYING": 1, "CLOSE": 1, "WAITING": potential_rows - 3},
        buy_condition="a strategy must read 40% on it")
    r["/api/freshness"] = {**r["/api/freshness"], "marks": [
        {"occ_symbol": "TSLA261002P00335000", "recorded": 0.95, "corrected": 0.95,
         "basis": "recorded", "shift": 0.0, "effective_age_s": 6.0,
         "divergence_dollars": 0.0}]}
    r["/api/shadow"] = shadow_payload()
    # SHADOW-PNL (6 Nov 2026): the shadow side's own today/week/all-time split,
    # `graded_by_signal`'s own statistics, synthetic but shaped exactly as
    # `_shadow_pnl_payload` serves it.
    _shadow_pnl_week = {
        "by_signal": [
            {"signal": "opening_drive", "n": 31, "wins": 10, "losses": 21,
             "unknown": 0, "net_dollars": -120.5, "sessions": 5,
             "effective_n": 6, "independent_wins": 2, "win_rate": 0.3226}],
        "rows_read": 31, "excluded_degraded": 0}
    r["/api/shadow_pnl"] = {
        "available": True, "asof": now_et()[:10],
        "today": {"by_signal": [], "rows_read": 0, "excluded_degraded": 0},
        "week": _shadow_pnl_week, "all_time": _shadow_pnl_week,
        "open_by_signal": {"opening_drive": 0},
        "strategy_groups": {
            "opening_drive": ["opening_drive"], "macd_rsi": ["macd_rsi"],
            "long_term": ["long_term"],
            "signal_desk": ["conviction", "momentum", "mean_reversion",
                           "macd_cross", "negative_gamma"]},
        "strategy_tiers": {
            "opening_drive": "shadow", "macd_rsi": "shadow",
            "long_term": "paper",
            "signal_desk": "shadow"},
        "no_data_strategies": [],
    }
    # STRATEGY-BOXES (6 Nov 2026): one box per strategy, synthetic but shaped
    # exactly as `_strategy_boxes_payload` serves it. `long_term` only under
    # `paper`; every other strategy, plus the lab books, only under `shadow`.
    _empty_split = {"wins": [], "losses": []}
    _empty_trend_window = {"wins": 0, "losses": 0, "win_change_pct": None,
                           "loss_change_pct": None}
    _empty_trend = {k: dict(_empty_trend_window)
                    for k in ("day", "week", "two_weeks", "four_weeks")}
    _box = {"potential": None, "open": None, "closed": _empty_split,
           "all": _empty_split, "last_trade_at": None, "tier": "shadow",
           "trend": dict(_empty_trend)}
    r["/api/strategy_boxes"] = {
        "available": True, "asof": now_et()[:10],
        "paper": {"long_term": {**_box, "tier": "paper"}},
        "shadow": {name: dict(_box) for name in
                  ("opening_drive", "macd_rsi", "signal_desk")},
        "lab_books": {}, "lab_books_note": None,
    }
    # TRADE-LEARNING-LOOP (7 Nov 2026): parameter proposals + demotion verdicts,
    # synthetic but shaped exactly as the real endpoint serves it.
    r["/api/parameter_proposals"] = {
        "available": True, "proposals": [],
        "demotions": {name: {"verdict": "review", "reasons": [], "independent_n": 0}
                     for name in ("opening_drive", "macd_rsi", "signal_desk",
                                  "long_term")},
    }
    # Audit 2026-11-07 section 3.7: model-proposed Strategy Lab books, active and
    # rejected alike -- synthetic but shaped exactly as the real endpoint serves it.
    r["/api/model_proposed_books"] = {"available": True, "proposals": []}
    # SHADOW-AUTO-PROMOTE (9 Nov 2026): every automatic settings switch-over, synthetic but
    # shaped exactly as the real endpoint serves it. Empty is correct and current today.
    r["/api/shadow_auto_promotions"] = {"available": True, "promotions": []}
    # The LLM Council tab (8 Nov 2026): the nightly parameter-council review -- synthetic
    # but shaped exactly as the real endpoint serves it. Empty is correct and current today.
    r["/api/llm_council"] = {"available": True, "status": "not_produced", "entries": None}
    # The daily review panel (9 Nov 2026): the once-a-day, end-of-session per-strategy
    # read-back -- synthetic but shaped exactly as the real endpoint serves it
    # (``_daily_review_unavailable``'s own "not_produced" shape). Nothing has been
    # written yet in-session, which is the honest, current state.
    r["/api/daily_review"] = {"available": False, "status": "not_produced",
                              "note": "no board has been written yet", "written_at": None,
                              "days": None, "tokens": None}
    # DRIVE-EARN-BACK (11 Nov 2026): opening_drive's real-trading readiness -- synthetic but
    # shaped exactly as the real endpoint serves it. Not yet eligible is the honest, current
    # state.
    r["/api/drive_earn_back"] = {
        "available": True, "eligible": False, "trades": 0, "trading_days": 0,
        "win_rate": None, "avg_pnl_dollars": None, "override_active": False, "reasons": []}
    # LLM-CONSOLE (13 Nov 2026): the per-strategy, per-day merge of the review/discussion
    # boards and the tuning/promotion data above -- synthetic but shaped exactly as the real
    # endpoint serves it. Nothing recorded yet in-session is the honest, current state.
    r["/api/llm_console"] = {"available": True, "gate": None,
                             "strategies": {name: {"days": [], "proposals": [],
                                                   "demotion": None, "auto_promotions": []}
                                           for name in ("opening_drive", "macd_rsi",
                                                        "long_term", "signal_desk")}}
    # MC-1: the money-confidence banner's read (synthetic numbers, as_of a
    # moment ago so the banner is not drawn stale).
    r["/api/money_confidence"] = {
        "available": True, "as_of": now_et(seconds=5), "bar": 0.7,
        "floor_days": 30, "skipped": 0,
        "strategies": {"opening_drive": {
            "n_days": 8, "days_needed": 22, "floor_days": 30,
            "mean_per_day": -41.2, "total": -329.6, "p": 0.04,
            "status": "insufficient"}},
        "all": {"n_days": 8, "days_needed": 22, "floor_days": 30,
                "mean_per_day": -41.2, "total": -329.6, "p": 0.04,
                "status": "insufficient"}}
    r["/api/signals"] = {
        "available": False, "threshold": 0.4, "signals": [], "actionable": 0,
        "contracts": 493, "had_reading": False, "last_ranked_at": None,
        "note": "no strategy formed a view",
        "desk": {"line": DESK_LINE, "at": now_et(seconds=25), "age_s": 25.0,
                 "crash": None, "cycles_scanned": 168,
                 "oldest_scanned_at": now_et(hours=2),
                 "entries": [
                     {"tag": "conviction", "label": "News strength", "direction": "up",
                      "score": 0.31, "bar": 0.4, "cleared": False, "state": None,
                      "held": None},
                     {"tag": "momentum", "label": "Momentum", "direction": None,
                      "score": None, "bar": None, "cleared": None, "state": "off",
                      "held": None}]}}
    r["/api/news"] = {
        **r["/api/news"],
        "upcoming": [
            {"name": "Q3 2026 deliveries", "when": "2026-10-02T09:01:00-04:00",
             "kind": "deliveries", "days": 3.7, "confirmed": False, "source": "cadence"},
            {"name": "jobs report Oct", "when": "2026-10-02T08:30:00-04:00",
             "kind": "macro", "days": 3.7, "confirmed": True, "source": "bls"}],
        "calendar": [
            {"kind": "earnings", "covered": True, "warning": "", "lapse": "",
             "refuses_new_positions_when_blind": True,
             "next": {"name": "Q3 2026 earnings", "when": "2026-10-21T16:05:00-04:00",
                      "confirmed": False, "source": "s"}},
            {"kind": "deliveries", "covered": True,
             "warning": "deliveries calendar: Q3 2026 deliveries is pencilled in for "
                        "2026-10-02 and still unconfirmed, with 4 trading day(s) left.",
             "lapse": "", "refuses_new_positions_when_blind": False,
             "next": {"name": "Q3 2026 deliveries", "when": "2026-10-02T09:01:00-04:00",
                      "confirmed": False, "source": "s"}},
            {"kind": "macro", "covered": True, "warning": "", "lapse": "",
             "refuses_new_positions_when_blind": False, "next": None}]}
    r["/api/contracts"] = {**r["/api/contracts"], **{
        k: r["/api/market"][k] for k in ("snapshot_ts", "data_age_s", "age_at_least_s",
                                         "age_is_measured", "stale")}}
    r["/api/refusals"] = {
        **r["/api/refusals"],
        "today": {"market_date": "2026-09-28", "total": 412,
                  "by_rule": {"NO_CANDIDATE": 400}, "undated": 0},
        "writer": {"last_at": now_et(seconds=25), "last_age_s": 25.0,
                   "unrecorded_checks": 0, "silent": False},
        "today_note": None,
        "rules": [{**x, "plain": "nothing worth buying was found"
                   if x["rule_code"] == "NO_CANDIDATE" else None}
                  for x in r["/api/refusals"]["rules"]]}
    # MONEY-FIGURES (25 Nov 2026): the live /api/pnl serves the mean, the SE and a one-sided 95% t bound on every window (a one-session
    # window serves `se: null` and the reason), so the page's width tests measure the real texts and not an older server's.
    _one = {"mean": -5.29, "se": None, "lower": None, "sessions": 1, "se_sessions": None, "lower_sessions": None,
            "se_why": "one session: the lots of one day are not independent"}
    _all = {"mean": -1.0, "se": 4.12, "lower": -7.95, "sessions": 7, "se_sessions": 5.31, "lower_sessions": -10.77, "se_why": None}
    r["/api/pnl"] = {**r["/api/pnl"], "today": {**r["/api/pnl"]["today"], **_one}, "week": {**r["/api/pnl"]["week"], **_one},
                     "all_time": {**r["/api/pnl"]["all_time"], **_all},
                     "by_day": [{**x, "se": None, "se_why": _one["se_why"]} for x in r["/api/pnl"]["by_day"]]}
    r["/api/pnl"] = {**r["/api/pnl"], "orphan_orders": [
        {"order_id": "sim-20dd", "occ_symbol": "TSLA260925C00400000", "contracts": 3,
         "price": 0.8, "venue": "simulator", "closed_at": "2026-09-22T09:32:41-04:00",
         "class": "explained", "today": False, "reason": "cross_venue",
         "held_at": ["webull"], "note": "n"}]}
    # `market_open` is True here: this is the IN-SESSION fixture. The saved pre-UI-7 payload says
    # False (it was captured after a close), and since UI-N5 (20 Nov 2026) the page reads that as
    # "market closed" and drops the "Binding now" line.
    r["/api/blockers"] = {**r["/api/blockers"], "binding_factor": "news",
                          "verdict": "News is the binding factor.", "market_open": True}
    # UI-3: the Graphs tab's TSLA series. Not served in this fixture, which is
    # exactly what a bot process older than the endpoint answers (the page draws
    # "not served", never a line).
    r["/api/intraday"] = {"available": False,
                          "note": "no five-minute series this cycle",
                          "last_bar_at": None, "last_bar_age_s": None, "stale": None}
    # UI-2b: the readers for the exit arms, the cost alternatives and the switches.
    # The arms are off (their default), no cost-alternatives report has been
    # written yet, and a few switches are on, off and unreadable.
    r["/api/exit_arms"] = exit_arms_off()
    r["/api/cost_alternatives"] = cost_alt_missing()
    r["/api/switches"] = switches_payload()
    # EV-2: the historical event study has not been produced on this fixture's host.
    r["/api/event_study"] = event_study_missing()
    # PM-B: the pre-market call. The recorder is off (its default), so the panel says so;
    # no row has been written, and the day is a weekend as far as this fixture's clock goes.
    r["/api/premarket"] = {
        "available": True, "note": None, "watch_only": True,
        "never_trades": "Never places, sizes or blocks a trade.",
        "recorder_enabled": False, "rule_version": "premarket-gap-news/v1",
        "as_of": now_et(seconds=3), "look_banner": None,
        "today": {"state": "no_session", "warning": False, "call": None, "reason": None,
                  "reason_words": None, "final": None, "called_at": None, "inputs": [],
                  "grade_state": None, "grade_due_at": None, "next_grade_attempt_at": None,
                  "move": None, "move_tradeable": None, "band": None, "open_print": None,
                  "end_print": None, "result": None, "excluded_reason": None},
        "report": None, "read_error": None, "rule": {}}
    # RESEARCH-RUNNER: a run written after yesterday's close, with one step of each kind a
    # reader has to tell apart. Synthetic, in the shape ``served_view`` serves it; long
    # sentences on purpose, because this is the panel most likely to overflow a phone.
    r["/api/research_daily"] = research_daily_payload()
    # MACD-RSI: the operator's reversal rule on paper. Synthetic, in the shape
    # ``_macd_rsi_payload`` serves it: a fresh state and two bars of today, one of them a signal
    # the risk rules refused. The block is on Home, so every page test sees it drawn.
    r["/api/macd_rsi"] = macd_rsi_payload()
    # MACD/RSI pages: the record-only watcher's per-symbol pages in ONE read (symbol=all),
    # in the shape ``macd_rsi_watch_view.payload_all`` serves them. Synthetic.
    r["/api/watch_macd_rsi"] = watch_macd_rsi_payload()
    # Two reads this fixture never served, so that a real browser logged a 404 console error for each
    # and every real-browser test that asserts "no console error" failed on them (found 3 Nov 2026,
    # when Chromium was first installed here; red at the base commit too): the Home tab's long-term
    # block and the Features tab's catalogue. Synthetic, in the shape each handler serves.
    r["/api/long_term"] = long_term_payload()
    r["/api/strategy_status"] = strategy_status_payload()
    # LEARNING-LOOP T3.5: a quiet session's loop report (complete, covering the latest session,
    # no pause on record). Without it the page's read of /api/rule_loop is a 404 and the strip
    # (rightly) says the automatic failure check cannot be confirmed.
    r["/api/rule_loop"] = RL.served(RL.report(now_et()[:10]))
    # ALL-TRADES (item 17, 18 Nov 2026): the page reads /api/data/all_trades?days=5 on every
    # refresh. Without a route here every real-browser test that asserts "no console error" fails
    # on a 404. Synthetic, in the shape `tbot.web.trades_view.assemble` serves it.
    r["/api/all_trades"] = all_trades_payload()
    return r


def _at_summary(n: int, net, unit: str) -> dict:
    """The served ``summary`` of a block (MONEY-FIGURES, 25 Nov 2026): built by the real functions on synthetic equal values. A
    block is one day, so it is one session and carries no SE of its own, with the reason."""
    from tbot.research.pnl_summary import summarize, summary_json

    values = [net / n] * n if n and net is not None else []
    out = summary_json(summarize(values, session_keys=["2026-11-18"] * len(values), unit=unit))
    out.pop("method", None)                     # served once at the top of the payload (`summary_method`), not in each block
    return out


def _at_counts(rows: int = 0, *, wins: int = 0, losses: int = 0, net=None, contracts: int = 0,
               independent: int = 0, open_: int = 0) -> dict:
    return {"rows": rows, "graded": wins + losses, "unknown": 0, "open": open_,
            "contracts": contracts, "independent_n": independent, "independent_wins": wins,
            "independent_losses": losses, "independent_net": net, "verdict": "insufficient",
            "win_rate": None, "floor": 30, "excluded_degraded": 0, "rows_collapsed": 0,
            "summary": _at_summary(independent, net, "window")}


def _at_paper_counts(rows: int = 0, *, wins: int = 0, losses: int = 0, net=None, contracts: int = 0,
                     independent: int = 0, open_: int = 0) -> dict:
    """The paper block's counts: the real totals of every lot (``lots*``) beside the independent windows
    (RD20-1, 20 Nov 2026: ``independent_n`` counts non-overlapping hold windows)."""
    return {**_at_counts(rows, wins=wins, losses=losses, net=net, contracts=contracts,
                         independent=independent, open_=open_),
            "lots": rows, "lots_wins": wins, "lots_losses": losses, "lots_net": net,
            "lots_summary": _at_summary(rows, net, "lot")}


def _at_row(kind: str, strategy: str, *, result: str, pnl, gate=None, at=None) -> dict:
    return {"kind": kind, "strategy": strategy, "signal": strategy,
            "source_table": "shadow_prediction", "source_id": 1,
            "at": at or now_et(minutes=30), "contract": "TSLA261120C00400000", "right": "call",
            "strike": 400.0, "expiry": "2026-11-20", "dte": 2, "quantity": 1, "entry": 1.2,
            "exit": 1.0 if result in ("win", "loss") else None, "exit_at": None, "due_at": None,
            "pnl_dollars": pnl, "pnl_basis": "before fees, modelled from the recorded book",
            "result": result, "gate": gate, "risk_allowed": gate is None, "independent": True,
            "repeats": 3}


def all_trades_payload() -> dict:
    """A `/api/all_trades` body as `trades_view.assemble` serves it (synthetic numbers)."""
    def blocks(**kinds) -> dict:
        return {k: {"ok": True, "note": None, "counts": c, "rows": rows, "rows_omitted": 0}
                for k, (c, rows) in kinds.items()}

    strategies = [
        {"name": "opening_drive", "kinds": blocks(
            paper=(_at_paper_counts(), []), shadow=(_at_counts(), []),
            what_if=(_at_counts(100, wins=0, losses=4, net=-90.0, contracts=17, independent=4),
                     [_at_row("what_if", "opening_drive", result="loss", pnl=-23.0,
                              gate="CONFIDENCE_BELOW_THRESHOLD")]))},
        {"name": "long_term", "kinds": blocks(
            paper=(_at_paper_counts(1, wins=1, net=12.0, contracts=1, independent=1),
                   [dict(_at_row("paper", "long_term", result="win", pnl=12.0), repeats=1)]),
            what_if=(_at_counts(), []))},
    ]
    return {
        "available": True, "as_of": now_et(), "today": now_et()[:10], "floor": 30, "row_cap": 60,
        "kinds": ["paper", "shadow", "what_if", "blocked"],
        "pnl_basis": {"paper": "after fees, from the ledger"},
        "summary_method": METHOD_SENTENCE,
        "days": [{"date": now_et()[:10], "is_today": True, "strategies": strategies,
                  "excluded_degraded": 0,
                  "ceilings": [{"label": "opening_drive confidence refusals",
                                "key": "shadow_confidence_refusal_max_rows_per_day", "used": 100,
                                "max": 100, "reached": True, "reached_at": now_et(minutes=20)}],
                  "desk": {"ok": True, "note": None, "readings": 12, "with_intent": 0,
                           "highest_confidence": 0.41, "highest_signal": "momentum", "cycles": 6},
                  "refusals": {"ok": True, "note": None, "total": 40,
                               "by_rule": [{"rule": "NO_CANDIDATE", "n": 30}]}}],
        "degraded": {"ok": True, "note": None, "excluded_rows": 0, "windows": []},
        "sources": [{"table": "shadow_prediction", "kind": "shadow", "label": "own picks",
                     "ok": True, "note": None, "newest_row_at": now_et(minutes=30), "age_s": 1800.0,
                     "rows_read": 0, "cadence_s": None, "cadence_note": "cadence not measured",
                     "stale": None}],
        "lab_note": "Strategy Lab trades are not listed here.",
        "shadow_totals_note": "These totals differ from the Shadow stats table above.",
        "paper_note": "Paper rows are closed Webull round trips, after fees.",
        "cycle": {"at": now_et(seconds=5), "age_s": 5.0, "cycle_seconds": 60.0, "stale": False},
    }


def watch_macd_rsi_payload() -> dict:
    line = ("PAPER EXPERIMENT, NOT A MEASURED EDGE. The MACD/RSI reversal rule is being run "
            "because the operator decided to run it. No profit is promised.")
    reading = {"state": "ok", "why": "", "bar_ts": now_et(minutes=10), "closes_at": now_et(minutes=5),
               "age_s": 12.0, "n_bars": 230, "holes": 0, "close": 770.1, "rsi": 47.3,
               "rsi_prev": 46.1, "macd": 0.12, "signal": 0.10, "hist": 0.02, "hist_prev": 0.01,
               "hist_prev2": 0.0, "adx": 24.0}

    def one(symbol: str, mode: str) -> dict:
        shadow = mode == "shadow"
        return {
            "paper_experiment": line, "evidence": {"doc": "docs/audit/research/macd-rsi-2026-10-18.md",
                                                   "line": "Evidence: 0 of 12 forms made money."},
            "available": True, "symbol": symbol, "now": now_et(seconds=1), "mode": mode,
            "mode_note": "Record only." if shadow else "TSLA trades on the paper account.",
            "session_date": "2026-10-23", "market_open_today": True, "watching": True,
            "live": {"state": "LIVE", "live": True, "why": "a final one-minute bar and a recent "
                     "watcher cycle", "cycle_at": now_et(seconds=20), "cycle_age_s": 20.0,
                     "newest_final_1m": now_et(minutes=1), "bar_age_s": 60.0,
                     "five_minute_bar_closes_at": now_et(minutes=5), "five_minute_age_s": 300.0,
                     "status": "no-signal", "side": None, "reason": "RSI 47.3 is between 30 and 70",
                     "in_window": True, "reading": reading, "phase": "session"},
            "profile": {"rsi_low": 30.0, "rsi_high": 70.0, "adx_flat": 20.0},
            "shadow_params": {"target_bp": 15.0, "stop_bp": 15.0, "cooloff_min": 15.0} if shadow else None,
            "recent_bars": [], "signals": [] if shadow else None, "trades": [] if shadow else None,
            "totals": ({"n_closed_trades": 0, "n_open": 0, "n_blocked": 0, "n_void": 0,
                        "n_sessions": 0, "floor_sessions": 30, "insufficient": True,
                        "label": "INSUFFICIENT: 0 of 30 sessions with a closed shadow trade. "
                                 "These are counts, not findings.",
                        "horizon_counts": {"30": 0, "60": 0}} if shadow else None),
            "premarket": None,
            "requests": {"cycles_today": 3, "asked_today": 3, "skipped_today": 0,
                         "last_skip": None, "budget": "at most one bars request per symbol"},
            "traded": None if shadow else {"available": True, "rows": [], "note": ""},
            "learned": None if shadow else {
                "name": "learned_15m", "label": "Learned profile, shadow only.", "shadow_only": True,
                "rule": "CALL only.", "signals": [], "trades": [], "latest_bar": None,
                "n_signals": 0, "n_closed": 0, "tally_note": ""}}

    # N13 (20 Nov 2026): SPY and QQQ were removed, so the endpoint serves TSLA's page alone.
    return {"available": True, "paper_experiment": line, "symbols": {"TSLA": one("TSLA", "traded")}}


def macd_rsi_payload() -> dict:
    bar = {"day": "2026-10-23", "side": None, "reason": "RSI 52.0 is between 30 and 70",
           "rsi": 52.0, "hist": 0.05, "hist_prev": 0.04, "adx": 25.0, "outcome": "none",
           "outcome_detail": None, "occ_symbol": None, "grade_30m": None, "grade_60m": None,
           "ret_30m_bp": None, "ret_60m_bp": None, "bid_30m": None, "bid_60m": None,
           "move_pct": None, "move_mult": None}
    return {
        "available": True, "why": "", "day": "2026-10-23", "rows_error": None,
        "age_s": 20.0, "stale": False, "stale_why": None, "market_closed": False,
        "cycle_seconds": 60.0, "computed_at": now_et(seconds=1),
        "state": {
            "as_of": now_et(seconds=20), "enabled": True, "switch_why": None, "bars_mode": "on",
            "params": {"rsi_low": 30.0, "rsi_high": 70.0, "rsi_exit": 50.0, "adx_flat": 20.0,
                       "window": "09:35-15:00", "max_fires": 10, "cooloff_min": 15.0,
                       "indicator_exit": True, "take_profit_dollars": 30.0},
            "last": {"bar_ts": now_et(minutes=10), "closes_at": now_et(minutes=5),
                     "status": "signal", "side": "call", "reason": "RSI 27.0 <= 30",
                     "rsi": 27.0, "macd": -0.5, "signal": -0.6, "hist": -0.09,
                     "hist_prev": -0.12, "adx": 24.0, "close": 345.1, "age_s": 12.0},
            "fires_today": 1, "fires_cap": 10, "open_position": None, "cooloff_until": None,
            "note": ""},
        "rows": [
            {**bar, "bar_ts": now_et(minutes=15), "closes_at": now_et(minutes=10),
             "status": "no-signal"},
            {**bar, "bar_ts": now_et(minutes=10), "closes_at": now_et(minutes=5),
             "status": "signal", "side": "call", "reason": "RSI 27.0 <= 30", "rsi": 27.0,
             "outcome": "refused-by-R17", "outcome_detail": "R17: earnings blackout"}]}


def research_daily_payload() -> dict:
    step = {"exit_code": 0, "seconds": 41.2, "ran": True, "nice": 19, "facts": {},
            "input_span": {}, "venue": "webull", "source": "webull_chain",
            "tier": "recorded quotes from the bot's own option book, replayed; not live fills"}
    return {
        "available": True, "status": "ok", "why": None, "path": "2026-10-12.json",
        "generated_at": now_et(hours=17.0), "generated_age_s": 61200.0,
        "stale": False, "stale_reasons": [],
        "market_date": "2026-10-12", "input_dates": ["2026-10-09", "2026-10-12"],
        "overall": "incomplete", "counts": {"insufficient": 1, "no_data": 1, "refused": 1},
        "forced_inside_market_hours": False,
        "ledger": {"copied": True, "error": None, "closed_entries": 72,
                   "first_entry_date": "2026-09-28", "last_entry_date": "2026-10-12",
                   "entries_in_input_dates": 9},
        "steps": [
            {**step, "name": "entry_arms", "status": "refused", "exit_code": 3, "seconds": 2.5,
             "command": "replay_entry_arms.py --parquet parquet --sqlite ledger.sqlite3 "
                        "--data-dir .trading-bot --out entry_arms.json",
             "why": "REFUSED: Mon 12 Oct 11:35 ET is inside the trading day (09:30 to 16:05). "
                    "This replay runs after the close on a trading day; nothing was read or "
                    "written."},
            {**step, "name": "entry_track", "status": "no_data", "seconds": 3.1,
             "command": "entry_track.py --entries entries.json --book-dir parquet --out 2026-10-12",
             "why": "9 entries fed, none with a recorded quote in the minutes after its fill "
                    "(9 with no quote, 0 refused): nothing was measured",
             "facts": {"entries_fed": 9, "entries_with_quotes": 0},
             "input_span": {"dates": ["2026-10-09", "2026-10-12"]}},
            {**step, "name": "exit_arms", "status": "insufficient", "exit_code": 4,
             "command": "replay_exit_arms.py --parquet parquet --sqlite ledger.sqlite3",
             "why": "11 closed lot(s) over 5 trading day(s), below the floor: a description of "
                    "the recorded paths, not a finding",
             "facts": {"closed_lots": 11, "trading_days": 5, "independent_windows": 6},
             "input_span": {"from": "2026-09-28", "to": "2026-10-12"}}],
        "not_run": "scripts/replay_tier.py (TRAIN-FF) is not run here: it needs a registry a "
                   "person has registered",
        "not_a_recommendation": "measured on recorded quotes; nothing here promotes, demotes "
                                "or sizes anything"}


def long_term_payload() -> dict:
    """``/api/long_term`` as ``long_term_view.payload`` serves it: switched on, nothing held yet."""
    return {
        "paper_experiment": "PAPER EXPERIMENT, NOT A MEASURED EDGE. The long-term rule is being run "
                            "because the operator decided to run it. No profit is promised.",
        "enabled": True, "available": True, "now": now_et(seconds=1), "open_positions": [],
        "n_open": 0, "n_closed_trades": 0, "sample_floor": 30, "insufficient": True,
        "label": "INSUFFICIENT: 0 of 30 closed trades. These are counts, not findings."}


def strategy_status_payload() -> dict:
    """``/api/strategy_status`` as ``_strategy_status_payload`` serves it. Synthetic rows."""
    rows = [
        {"name": "opening_drive", "status": "live",
         "description": "Buys the first move off the official open.",
         "evidence": "A decision acted on by the operator; not a measured edge."},
        {"name": "long_term", "status": "built_off",
         "description": "Buys a 14 to 90 day contract and sells at a 15% gain.",
         "evidence": "Over a negative backtest; credence 5%."},
        {"name": "spy_qqq_live", "status": "not_built",
         "description": "Trades SPY and QQQ.", "evidence": "Shelved by the operator."}]
    return {"available": True, "features": rows, "states": ["live", "built_off", "not_built"],
            "counts": {"live": 1, "built_off": 1, "not_built": 1}, "note": "synthetic catalogue"}

