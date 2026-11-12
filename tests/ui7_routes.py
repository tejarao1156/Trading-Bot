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
            "long_term": ["long_term"], "strategy_space": ["strategy_space"],
            "signal_desk": ["conviction", "momentum", "mean_reversion",
                           "macd_cross", "negative_gamma"]},
        "strategy_tiers": {
            "opening_drive": "shadow", "macd_rsi": "shadow",
            "long_term": "paper", "strategy_space": "shadow",
            "signal_desk": "shadow"},
        "no_data_strategies": ["strategy_space"],
        "strategy_space_note": (
            "strategy_space's shadow activity is tracked in its own store "
            "(tbot.shadow_learning.strategy_space.shadow.ShadowBook), never in "
            "shadow_prediction, so it cannot be read from here; see "
            "/api/strategies for its own record."),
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
                  ("opening_drive", "macd_rsi", "signal_desk", "strategy_space")},
        "lab_books": {}, "lab_books_note": None,
    }
    # TRADE-LEARNING-LOOP (7 Nov 2026): parameter proposals + demotion verdicts,
    # synthetic but shaped exactly as the real endpoint serves it.
    r["/api/parameter_proposals"] = {
        "available": True, "proposals": [],
        "demotions": {name: {"verdict": "review", "reasons": [], "independent_n": 0}
                     for name in ("opening_drive", "macd_rsi", "signal_desk",
                                  "long_term", "strategy_space")},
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
    r["/api/pnl"] = {**r["/api/pnl"], "orphan_orders": [
        {"order_id": "sim-20dd", "occ_symbol": "TSLA260925C00400000", "contracts": 3,
         "price": 0.8, "venue": "simulator", "closed_at": "2026-09-22T09:32:41-04:00",
         "class": "explained", "today": False, "reason": "cross_venue",
         "held_at": ["webull"], "note": "n"}]}
    r["/api/blockers"] = {**r["/api/blockers"], "binding_factor": "news",
                          "verdict": "News is the binding factor."}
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
    # STRATEGY-SPACE: the Strategies tab, in the shape ``strategy_space_view.payload`` serves it.
    # Synthetic: no view.json has been recorded from the live bot (the writer is built beside the
    # page), so the 54 boxes, the readings and the evidence are made up and say so in their text.
    r["/api/strategies"] = strategies_payload()
    # Two reads this fixture never served, so that a real browser logged a 404 console error for each
    # and every real-browser test that asserts "no console error" failed on them (found 3 Nov 2026,
    # when Chromium was first installed here; red at the base commit too): the Home tab's long-term
    # block and the Features tab's catalogue. Synthetic, in the shape each handler serves.
    r["/api/long_term"] = long_term_payload()
    r["/api/strategy_status"] = strategy_status_payload()
    return r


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

    return {"available": True, "paper_experiment": line,
            "symbols": {"TSLA": one("TSLA", "traded"), "SPY": one("SPY", "shadow"),
                        "QQQ": one("QQQ", "shadow")}}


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


# ---- STRATEGY-SPACE (3 Nov 2026): the Strategies tab ---------------------------------------------
# The 50 gallery entries and the bot's 4, grouped as docs/strategy-space.md sections 3 and 8 group
# them: 18 adapted, 12 "same as" (a parent's signal, repeated), 15 not applicable, 5 method. The
# ids and the grouping are the design's; every title, line of logic and number below is SYNTHETIC.
SS_ADAPT = {
    "O01": ("S-SMA2050D", "daily"), "O02": ("S-RSI35D", "daily"), "O03": ("S-RSI40D", "daily"),
    "O04": ("S-PULLBACK", "daily filter + 1-min"), "O05": ("S-BRK20D", "daily level + 1-min"),
    "O10": ("S-RSI38D", "daily"), "O15": ("S-RSI30M5", "5-min"),
    "O16": ("S-BRK12M30", "30-min level + 1-min"), "O19": ("S-MOM126D", "daily"),
    "O20": ("S-DON55D", "daily"), "W01": ("S-SMA50200D", "daily"), "W03": ("S-RSI35W", "weekly"),
    "W07": ("S-RSI35M15", "15-min"), "W08": ("S-EMA921M1", "1-min"),
    "W09": ("S-SMA1030H1", "60-min"), "W21": ("S-BB20D", "daily"), "W22": ("S-MACDD", "daily"),
    "W25": ("S-MA63252D", "daily"),
}
SS_SAME_AS = {
    "O06": "S-SMA2050D", "O08": "S-SMA2050D", "O09": "S-SMA2050D", "O11": "S-SMA2050D",
    "O12": "S-SMA2050D", "O18": "S-SMA2050D", "O13": "S-RSI35D", "O07": "S-BRK20D",
    "W23": "S-MOM126D", "W02": "S-SMA50200D", "W10": "S-SMA50200D", "W17": "S-SMA50200D",
}
SS_METHOD = ("WF01", "WF02", "WF03", "WF04", "WF05")
SS_GALLERY_IDS = ([f"O{i:02d}" for i in range(1, 21)] + [f"W{i:02d}" for i in range(1, 26)]
                  + [f"WF{i:02d}" for i in range(1, 6)])
SS_NA = tuple(i for i in SS_GALLERY_IDS
              if i not in SS_ADAPT and i not in SS_SAME_AS and i not in SS_METHOD)
# The tabs are the catalogue's own (``BotStrategy.tab`` in tbot.shadow_learning.strategy_space.catalog). UI-8
# step 1 (2026-11-05) cut the dashboard to two tabs ("paper", "shadow"): the drive, MACD/RSI and
# the long-term strategy each have their real panel on Paper Trading, the signal desk's table is
# on Shadow/Learning.
SS_BOTS = (
    ("BOT-DRIVE", "Opening drive", "Buys the first 15 minutes' move off the official open.",
     "/api/opening_drive", "paper"),
    ("BOT-MACDRSI", "MACD/RSI reversal", "Buys a reversal when RSI is at an extreme and MACD turns.",
     "/api/macd_rsi", "paper"),
    ("BOT-LONGTERM", "Long-term", "Buys a 14 to 90 day contract and sells at a 15% gain.",
     "/api/long_term", "paper"),
    ("BOT-DESK", "Signal desk", "Ranks the cycle's signals and buys the best that clears the bar.",
     "/api/signals", "shadow"),
)


def _ss_side(sid: str, side: str, *, fired: bool = False, status: str = "INSUFFICIENT",
             n: int = 0) -> dict:
    decided = status in ("ELIGIBLE", "NEGATIVE")
    return {
        "reading": {"bar_end": now_et(minutes=3), "fired": fired,
                    "refused": None if n or fired else "warm-up: need 51 daily bars, have 40",
                    "values": {"rsi": 28.4 if side == "call" else 61.2, "close": 345.1},
                    "note": "synthetic reading"},
        "evidence": {"status": status, "tier": "underlying" if n else None,
                     "units": "bp" if n else "", "n": n,
                     "mean": 8.1 if decided else None, "sd": 40.0 if decided else None,
                     "bound": 1.2 if decided else None, "score": 0.31 if decided else None,
                     "folds_positive": 4 if decided else None,
                     "folds_counted": 5 if decided else None,
                     "window_first": "2019-01-02" if n else None,
                     "window_last": "2026-10-30" if n else None, "note": "synthetic evidence"},
        "shadow": {"open": 0, "closed": 3 if fired else 0, "wins": 1 if fired else 0,
                   "pnl_sum": 4.2 if fired else 0.0,
                   "last": ({"strategy_id": sid, "side": side, "bar_end": now_et(hours=2),
                             "contract": "TSLA261120C00440000", "entry_at": now_et(hours=2),
                             "entry_ask": 9.8, "exit_at": now_et(hours=1), "exit_bid": 10.2,
                             "exit_reason": "TAKE_PROFIT", "pnl_dollars": 4.2,
                             "would_be_blocked_by": None, "stale_quotes": False}
                            if fired else None),
                   "note": None},
    }


def _ss_sides(sid: str) -> dict:
    if sid == "S-RSI30M5":
        return {"call": _ss_side(sid, "call", fired=True, status="ELIGIBLE", n=44),
                "put": _ss_side(sid, "put", status="INSUFFICIENT", n=12)}
    return {"call": _ss_side(sid, "call"), "put": _ss_side(sid, "put")}


def strategies_view(*, as_of: str | None = None, market_date: str = "2026-11-03") -> dict:
    """A view.json body in the shape of docs/strategy-space.md section 14.1. SYNTHETIC."""
    boxes: list[dict] = []
    for eid in SS_GALLERY_IDS:
        box = {"id": eid, "kind": "gallery", "title": f"Gallery example {eid}",
               "source_file": f"{eid.lower()}.py",
               "source_url": f"https://example.test/quantjourney-bt/strategies/{eid.lower()}.py",
               "source_lines": "54-55 synthetic features; 67-70 synthetic entry", "real_signal": True,
               "logic": f"Synthetic plain-words logic for {eid}.", "bars": "daily",
               "instrument": "synthetic", "relevance": 5, "reason": f"synthetic reason for {eid}",
               "strategy_id": None, "sides": {}}
        if eid in SS_ADAPT:
            sid, bars = SS_ADAPT[eid]
            box.update(decision="ADAPT", strategy_id=sid, bars=bars, sides=_ss_sides(sid))
        elif eid in SS_SAME_AS:
            sid = SS_SAME_AS[eid]
            box.update(decision="SAME_AS", strategy_id=sid, sides=_ss_sides(sid))
        elif eid in SS_METHOD:
            box.update(decision="METHOD")
        else:
            box.update(decision="NA")
        boxes.append(box)
    for bid, title, logic, endpoint, tab in SS_BOTS:
        boxes.append({"id": bid, "kind": "bot", "title": title, "logic": logic,
                      "endpoint": endpoint, "tab": tab})
    return {
        "schema": 1, "as_of": as_of or now_et(seconds=20), "market_date": market_date,
        "enabled": True, "mode": "act",
        "evidence": {"status": "ok", "generated_at": now_et(hours=9), "git_sha": "0123abc",
                     "hurdle_bp": 11.5, "z": 2.77, "note": "synthetic evidence header"},
        "selector": {"open_lot": None, "fires_today": 1, "cap": 6, "last_pick": None,
                     "last_no_pick": "no eligible strategy fired"},
        "note": None, "settings_notes": [],
        "inputs": {"minutes": {"live": 120, "total": 3900, "history_sessions": 10,
                               "history_error": None, "newest_end": now_et(minutes=1),
                               "source": "webull", "stale": None},
                   "daily": {"ok": True, "reason": None, "sessions": 260}},
        "possible_buys": {
            "call": {"occ": "TSLA261120C00440000", "expiry": "2026-11-20", "strike": 440.0,
                     "ask": 9.8, "bid": 9.6, "delta": 0.52, "limit": 9.85, "friction": 0.2,
                     "priced_at": now_et(seconds=20)},
            "put": {"none": "no contract passed the cost gate", "priced_at": now_et(seconds=20)}},
        "ranking": _ss_ranking(),
        "boxes": boxes,
    }


def _ss_box_counts(boxes: list[dict]) -> dict:
    groups = ("bot", "ADAPT", "SAME_AS", "NA", "METHOD")
    got = {g: 0 for g in groups}
    for b in boxes:
        got["bot" if b.get("kind") == "bot" else b["decision"]] += 1
    return {"expected": {"total": 54, "bot": 4, "ADAPT": 18, "SAME_AS": 12, "NA": 15, "METHOD": 5},
            "received": {"total": len(boxes), **got, "other": 0},
            "complete": len(boxes) == 54, "problems": []}


def strategies_payload(*, age_s: float = 20.0, stale: bool = False, stale_why: str = "",
                       **view_kw) -> dict:
    """``/api/strategies`` as ``strategy_space_view.payload`` serves it for a good view."""
    view = strategies_view(**view_kw)
    return {**view, "available": True, "age_s": age_s, "stale": stale, "stale_why": stale_why,
            "market_closed": False, "cycle_seconds": 60.0, "box_counts": _ss_box_counts(view["boxes"])}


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


def _ss_ranking() -> list[dict]:
    """Every side, best first, as the writer lists them: two eligible, then the rest."""
    first = [{"strategy_id": "S-RSI30M5", "side": "call", "status": "ELIGIBLE", "tier": "underlying",
              "n": 44, "score": 0.31, "fired_now": True, "title": "Market RSI mean reversion",
              "from_ids": ["O15"]},
             {"strategy_id": "S-SMA2050D", "side": "put", "status": "ELIGIBLE", "tier": "option",
              "n": 31, "score": 0.12, "fired_now": False, "title": "Market SMA crossover",
              "from_ids": ["O01", "O06", "O08", "O09", "O11", "O12", "O18"]}]
    rest = [{"strategy_id": sid, "side": side, "status": "INSUFFICIENT",
             "tier": "underlying" if (sid, side) == ("S-RSI30M5", "put") else None,
             "n": 12 if (sid, side) == ("S-RSI30M5", "put") else 0, "score": None,
             "fired_now": False, "title": None, "from_ids": []}
            for sid in sorted({v[0] for v in SS_ADAPT.values()}) for side in ("call", "put")
            if (sid, side) not in (("S-RSI30M5", "call"), ("S-SMA2050D", "put"))]
    return first + rest
