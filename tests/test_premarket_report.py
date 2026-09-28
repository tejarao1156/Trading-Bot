"""The report: the 30-call floor, the looks, the base rate, the process figures.

Build group PM-A, DESIGN-premarket-predictor-2026-09-28 sections 7 and 12
(CC22-CC27, CC35-CC37, CC40, CC44). Every test is named after the mistake it
guards and was mutation-proven.
"""
from __future__ import annotations

import datetime as dt
import json
import logging

import pytest
from _premarket_support import (
    MON,
    SOURCE,
    SYMBOL,
    BarsRead,
    Providers,
    et,
    gap_quote,
    make_db,
    minute_series,
    put_row,
    recorder,
    trading_days,
)

from tbot.compute import premarket as pm
from tbot.learning import premarket as lp
from tbot.learning.evidence import _wilson_lower, _z_for
from tbot.learning.premarket import analyze, boot_line, build_report, build_view, outage_streak
from tbot.market_calendar import session_for
from tbot.storage import premarket_call as store

UP, DN, FLAT = 0.01, -0.01, 0.0005


def _seed(conn, spec, *, start=dt.date(2026, 6, 1), **kw):
    """Rows for ``spec`` = [(call, move), ...] on consecutive trading days."""
    days = trading_days(len(spec), start=start)
    for day, (call, move) in zip(days, spec, strict=True):
        put_row(conn, day, call=call, move=move, **kw)
    return days


def _report(conn, **kw):
    return analyze(store.rows_for(conn, SYMBOL), **kw)


def _two_sided(rose_up, fell_up, flat_up, rose_dn, fell_dn, flat_dn):
    spec = ([("up", UP)] * rose_up + [("up", DN)] * fell_up + [("up", FLAT)] * flat_up
            + [("down", UP)] * rose_dn + [("down", DN)] * fell_dn
            + [("down", FLAT)] * flat_dn)
    return spec


# ------------------------------------------------------------------ the base
def test_the_base_rate_was_fifty_percent(tmp_path):
    """CC22: a rule that calls up on all 30 mornings, 27 rising past the toll. Its
    base is 27/30 -- the drift -- not 0.5, so it is not admitted."""
    calls = ["up"] * 30
    moves = [UP] * 27 + [-0.003] * 3
    costs = [pm.cost_fraction(380.0)] * 30
    assert pm.base_rate(calls, moves, costs) == pytest.approx(27 / 30)
    # The CC22 numbers exactly: 20 of 30 rose past the toll.
    assert pm.base_rate(calls, [UP] * 20 + [DN] * 10, costs) == pytest.approx(20 / 30)

    conn = make_db(tmp_path)
    _seed(conn, [("up", m) for m in moves])
    report = _report(conn)
    rule = report.looks[0].claims[0]
    assert rule.wins == 27 and rule.base_rate == pytest.approx(0.9)
    assert rule.lower_bound < rule.base_rate
    assert rule.admitted is False and report.status == "no_edge"


def test_the_break_even_was_a_symmetric_constant(tmp_path):
    """Its own payoffs: small wins and rare large losses need a HIGH hit rate."""
    cost = pm.cost_fraction(380.0)
    calls = ["up"] * 4
    small_win, big_loss = 0.005, -0.02
    be = pm.break_even(calls, [small_win] * 3 + [big_loss], [cost] * 4)
    win, loss = small_win - cost, cost - big_loss
    assert be == pytest.approx(loss / (win + loss))
    assert be > 0.8 and be != pytest.approx(0.529)
    assert pm.break_even(["up"] * 2, [0.01, 0.02], [cost] * 2) == 0.0      # nothing lost
    assert pm.break_even(["up"] * 2, [-0.01, -0.02], [cost] * 2) == 1.0    # nothing won
    assert pm.break_even([], [], []) is None

    # A good two-sided rule that wins small and loses big: it beats the base
    # rate (0.5) and is still refused, because it does not pay its own toll.
    conn = make_db(tmp_path)
    spec = ([("up", 0.003)] * 14 + [("up", -0.02)] + [("down", -0.003)] * 14
            + [("down", 0.02)])
    _seed(conn, spec)
    rule = _report(conn).looks[0].claims[0]
    assert rule.wins == 28 and rule.base_rate == pytest.approx(0.5)
    assert rule.break_even > 0.9
    assert rule.lower_bound > rule.base_rate
    assert rule.admitted is False


def test_the_base_rate_was_taken_from_each_calls_own_outcomes(tmp_path):
    """CC36, both worked examples of section 7.3, rule and mirror."""
    z = _z_for(6)
    assert z == pytest.approx(2.6383, abs=1e-3)

    conn = make_db(tmp_path)
    _seed(conn, _two_sided(15, 3, 2, 1, 7, 2))
    look = _report(conn).looks[0]
    rule, mirror = look.claims
    assert (rule.wins, rule.n) == (22, 30)
    assert rule.base_rate == pytest.approx(0.4667, abs=1e-4)
    assert rule.base_rate != pytest.approx(22 / 30)          # not the subgroup reading
    assert rule.lower_bound == pytest.approx(0.4925, abs=1e-4)
    assert rule.lower_bound == pytest.approx(_wilson_lower(22, 30, z))
    assert rule.lower_bound > rule.base_rate                  # goes on to break-even
    assert mirror.wins == 4
    assert mirror.base_rate == pytest.approx(0.40, abs=1e-4)
    assert mirror.lower_bound == pytest.approx(0.0395, abs=1e-4)
    assert mirror.admitted is False

    # The 19-win variant: 13 + 6 wins, 14 rose and 10 fell overall.
    conn2 = make_db(tmp_path / "b")
    _seed(conn2, _two_sided(13, 4, 3, 1, 6, 3))
    rule2 = _report(conn2).looks[0].claims[0]
    assert rule2.wins == 19
    assert rule2.base_rate == pytest.approx(0.4222, abs=1e-4)
    assert rule2.lower_bound == pytest.approx(0.3976, abs=1e-4)
    assert rule2.admitted is False
    assert "base rate" in rule2.reason


# ----------------------------------------------------------- floor and looks
def test_a_statistic_below_the_floor_was_shown_as_a_rate(tmp_path):
    """CC23: 29 graded calls. Insufficient, and not one performance rate."""
    conn = make_db(tmp_path)
    _seed(conn, [("up", UP if i % 2 else DN) for i in range(29)])
    report = _report(conn)
    assert report.status == "insufficient" and report.graded_calls == 29
    assert report.looks == () and report.descriptives is None and not report.complete
    assert report.right + report.wrong + report.flat == 29
    assert all(isinstance(v, int) for v in (report.right, report.wrong, report.flat))

    def keys(node):
        if isinstance(node, dict):
            for k, v in node.items():
                yield k
                yield from keys(v)
        elif isinstance(node, (list, tuple)):
            for v in node:
                yield from keys(v)

    banned = {"base_rate", "break_even", "lower_bound", "hit_rate", "win_rate",
              "right_rate", "percent", "mean_abs_move_called"}
    assert not banned & set(keys(report.as_dict()))
    view = build_view(conn, et(10, 0, day=dt.date(2026, 9, 29)))
    assert view.report.looks == () and view.look_banner is None


def test_the_verdict_was_re_tested_every_morning(tmp_path):
    """CC24: 31..44 graded calls. The verdict stays look 1's."""
    first = _two_sided(15, 3, 2, 1, 7, 2)
    conn = make_db(tmp_path)
    _seed(conn, first)
    at_30 = _report(conn)
    for extra in range(1, 15):
        conn_n = make_db(tmp_path / f"n{extra}")
        _seed(conn_n, first + [("up", UP)] * extra)
        report = _report(conn_n)
        assert report.graded_calls == 30 + extra
        assert len(report.looks) == 1 and report.looks[0].n == 30
        assert report.looks[0] == at_30.looks[0], f"the verdict moved at {30 + extra}"
        assert report.status == at_30.status


def test_one_huge_gap_morning_carried_the_verdict(tmp_path):
    """CC25: look 1 is admitted, but only with one +8% morning."""
    spec = ([("up", UP)] * 10 + [("up", 0.08)] + [("up", DN)] * 4
            + [("down", DN)] * 14 + [("down", UP)])
    conn = make_db(tmp_path)
    _seed(conn, spec)
    rule = _report(conn).looks[0].claims[0]
    # On the full sample it clears both the base and the break-even ...
    assert rule.lower_bound > rule.base_rate and rule.lower_bound > rule.break_even
    # ... and it does not survive losing any single morning.
    assert rule.holds_without_any_one_morning is False
    assert rule.admitted is False
    assert _report(conn).status == "no_edge"


def test_the_leave_one_out_check_refused_every_first_look_on_the_floor(tmp_path):
    """The floor applies to the FULL sample only; a clean, broad edge admitted at
    30 must not fail because n - 1 = 29 is under the floor."""
    spec = [("up", UP)] * 15 + [("down", DN)] * 15         # 30 wins in 30
    # Two-sided, a base of 0.5, every call right and no loss to pay for.
    conn = make_db(tmp_path)
    _seed(conn, spec)
    rule = _report(conn).looks[0].claims[0]
    assert rule.holds_without_any_one_morning is True
    assert rule.admitted is True
    assert _report(conn).status == "edge_follow"


def test_a_reliably_wrong_rule_was_reported_as_no_edge(tmp_path):
    """CC35: the rule is always wrong, so the mirror clears. `edge_fade`."""
    spec = [("up", DN)] * 15 + [("down", UP)] * 15
    conn = make_db(tmp_path)
    _seed(conn, spec)
    report = _report(conn)
    rule, mirror = report.looks[0].claims
    assert rule.wins == 0 and rule.admitted is False
    assert mirror.wins == 30 and mirror.admitted is True
    assert report.status == "edge_fade"


def test_the_report_completes_after_the_third_look_and_freezes(tmp_path):
    spec = [("up", UP)] * 30 + [("down", DN)] * 30 + [("up", DN)] * 5
    conn = make_db(tmp_path)
    _seed(conn, spec)
    report = _report(conn)
    assert report.complete is True and len(report.looks) == 3
    assert [look.n for look in report.looks] == [30, 45, 60]
    assert report.process.next_look_at_calls is None
    assert report.status == report.looks[-1].status


# ------------------------------------------------------- rule identity, versions
_PINNED = {"premarket-gap-news/v1": "2cae2586f41834ba"}
"""The fingerprint of every constant in ``rule_params()``, per version. A new
version adds a line here on purpose; editing a constant does not."""


def test_a_rule_constant_changed_without_a_new_rule_version(monkeypatch):
    """CC26: GAP_MIN 0.0030 -> 0.0025 with the version unchanged fails the build."""
    assert pm.RULE_VERSION in _PINNED, "a new rule version needs a pinned fingerprint"
    assert pm.params_fingerprint() == _PINNED[pm.RULE_VERSION], (
        "a pre-registered constant changed without a new RULE_VERSION")
    stored = json.loads(pm.params_json())
    assert stored["gap_min"] == 0.0030 and stored["gap_source"] == pm.GAP_SOURCE
    assert stored["gex_source"] == "webull_chain" and stored["looks"] == [30, 45, 60]
    # The pin really does notice a change.
    monkeypatch.setattr(pm, "GAP_MIN", 0.0025)
    assert pm.params_fingerprint() != _PINNED[pm.RULE_VERSION]
    # The operational constants are outside the version: they change no call.
    monkeypatch.setattr(pm, "OUTAGE_STREAK_WARN", 3)
    monkeypatch.setattr(pm, "GRADE_RETRY_BACKOFF_S", 60.0)
    monkeypatch.setattr(pm, "GAP_MIN", 0.0030)
    assert pm.params_fingerprint() == _PINNED[pm.RULE_VERSION]


def test_rows_from_two_rule_versions_were_pooled(tmp_path):
    """CC27: the report reads the current version only, and shows the other's count."""
    conn = make_db(tmp_path)
    days = trading_days(40)
    for day in days[:30]:
        put_row(conn, day, call="up", move=DN)
    for day in days[30:]:
        put_row(conn, day, call="up", move=UP, rule_version="premarket-gap-news/v0")
    report = _report(conn)
    assert report.graded_calls == 30
    assert report.process.other_version_rows == {"premarket-gap-news/v0": 10}
    assert report.process.sessions_observed == 30
    assert report.looks[0].claims[0].wins == 0            # v0's wins are not pooled in


# ------------------------------------------------------------ process figures
def test_the_floor_hid_the_call_rate_the_projection_needs(tmp_path):
    """CC37: 10 graded calls from 16 sessions (4 small_gap, 1 news_disagrees, 1 missed)."""
    conn = make_db(tmp_path)
    days = trading_days(16, start=dt.date(2026, 8, 3))
    for day in days[:10]:
        put_row(conn, day, call="up", move=UP if day.day % 2 else DN)
    for day in days[10:14]:
        put_row(conn, day, call="no_call", move=UP, reason="small_gap")
    put_row(conn, days[14], call="no_call", move=UP, reason="news_disagrees")
    session = session_for(days[15])
    assert store.write_missed(conn, market_date=days[15], symbol=SYMBOL,
                              rule_version=pm.RULE_VERSION, params_json="{}",
                              session_open=session.open, session_close=session.close,
                              at=session.open + dt.timedelta(minutes=1), last_error=None)
    report = _report(conn, today=MON)
    p = report.process
    assert (p.sessions_observed, p.calls, p.call_rate) == (16, 10, 10 / 16)
    assert p.no_call_reasons == {"small_gap": 4, "news_disagrees": 1}
    assert p.news_veto_count == 1 and p.missed == 1
    assert p.label == "process measurement, not a finding"
    assert p.projection_label.startswith("projection")
    # Look 1 needs 20 more calls at 10/16 a session: 32 sessions on.
    expected, seen, d = None, 0, MON
    while seen < 32:
        d += dt.timedelta(days=1)
        if session_for(d) is not None:
            seen += 1
            expected = d.isoformat()
    assert p.projected_next_look_date == expected
    # The performance side is counts only.
    assert report.status == "insufficient" and report.looks == ()
    assert report.right + report.wrong + report.flat == 10
    assert report.descriptives is None


def test_lead_time_and_retry_figures_are_process_measurements(tmp_path):
    conn = make_db(tmp_path)
    days = trading_days(5)
    for day, lead, attempts in zip(days, (300.0, 240.0, 60.0, 50.0, 10.0),
                                   (1, 1, 2, 2, 3), strict=True):
        put_row(conn, day, call="up", move=UP, lead_s=lead, attempts=attempts)
    p = _report(conn).process
    assert (p.calls_first_attempt, p.calls_retried) == (2, 3)
    assert (p.lead_s_min, p.lead_s_median, p.lead_s_max) == (10.0, 60.0, 300.0)


# ----------------------------------------------------------- the outage alarm
def _outage_rows(conn, reasons):
    days = trading_days(len(reasons), start=dt.date(2026, 8, 3))
    for day, reason in zip(days, reasons, strict=True):
        if reason == "missed":
            session = session_for(day)
            store.write_missed(conn, market_date=day, symbol=SYMBOL,
                               rule_version=pm.RULE_VERSION, params_json="{}",
                               session_open=session.open, session_close=session.close,
                               at=session.open, last_error=None)
        else:
            put_row(conn, day, call="no_call", reason=reason, move=None,
                    gap_why="no provider" if reason == "no_usable_gap" else None,
                    fields={"gap_usable": 0 if reason == "no_usable_gap" else 1})
    return days


def test_a_dead_gap_source_looked_like_a_run_of_quiet_mornings(tmp_path, caplog):
    """CC40, recorder and report side."""
    conn = make_db(tmp_path)
    days = _outage_rows(conn, ["small_gap", "no_usable_gap", "no_usable_gap"])
    streak = outage_streak(store.rows_for(conn, SYMBOL))
    assert streak.alarm == "gap_source_down" and streak.length == 2 and streak.warn
    assert streak.first_date == days[1].isoformat() and streak.last_why == "no provider"

    # Two quiet mornings (small_gap) raise nothing.
    quiet = make_db(tmp_path / "q")
    _outage_rows(quiet, ["small_gap", "small_gap"])
    assert outage_streak(store.rows_for(quiet, SYMBOL)) is None
    contrary = make_db(tmp_path / "c")
    _outage_rows(contrary, ["no_usable_gap", "news_disagrees", "no_usable_gap"])
    s = outage_streak(store.rows_for(contrary, SYMBOL))
    assert s.length == 1 and s.warn is False

    # A missed session between two outage sessions neither counts nor breaks.
    gap = make_db(tmp_path / "m")
    _outage_rows(gap, ["no_usable_gap", "missed", "no_usable_gap"])
    s = outage_streak(store.rows_for(gap, SYMBOL))
    assert s.length == 2 and s.warn
    news = make_db(tmp_path / "n")
    _outage_rows(news, ["news_unknown", "news_unknown"])
    assert outage_streak(store.rows_for(news, SYMBOL)).alarm == "news_source_down"

    # The recorder writes ONE WARN line on the cycle that finalises the second
    # outage morning, and none for the first.
    live = make_db(tmp_path / "live")
    r = recorder(live, gap=None, bars=None, clusters=None, news_health=None)
    tue = dt.date(2026, 9, 29)
    with caplog.at_level(logging.WARNING, logger="tbot.learning.premarket"):
        r.run(et(9, 25))
        r.run(et(9, 30))
        assert not [x for x in caplog.records if "gap_source_down" in x.getMessage()]
        r.run(et(9, 25, day=tue))
        r.run(et(9, 30, day=tue))
        r.run(et(9, 31, day=tue))
    lines = [x for x in caplog.records if "gap_source_down" in x.getMessage()]
    assert len(lines) == 1 and lines[0].levelno == logging.WARNING
    assert "2 consecutive sessions" in lines[0].getMessage()
    assert "no provider" in lines[0].getMessage()
    assert boot_line(live, et(10, 0, day=tue)).endswith("gap_source_down x2 since 2026-09-28")
    assert build_view(live, et(10, 0, day=tue)).report.process.outage.warn


# --------------------------------------------------------------- the look signal
def _thirty_calls_the_last_one_pending(conn):
    days = trading_days(29, start=dt.date(2026, 8, 3))
    for i, day in enumerate(days):
        put_row(conn, day, call="up", move=UP if i % 2 else DN)


def test_a_look_was_reached_and_nothing_said_so(tmp_path, caplog):
    """CC44: the grading cycle that brings the count to 30 says so, once; a restart
    does not repeat it, and the boot line and the page still carry the status."""
    conn = make_db(tmp_path)
    _thirty_calls_the_last_one_pending(conn)
    p = Providers(quote=gap_quote(gap=0.008),
                  bars=BarsRead(minute_series(session_for(MON)), SOURCE))
    r = recorder(conn, p)
    r.run(et(9, 25))
    assert build_report(conn).graded_calls == 29

    with caplog.at_level(logging.WARNING, logger="tbot.learning.premarket"):
        r.run(et(9, 46))
        assert build_report(conn).graded_calls == 30
        r.run(et(9, 47))
        r.run(et(9, 58))
        restarted = recorder(conn, p)
        restarted.run(et(10, 0))
        restarted.run(et(10, 1))
    lines = [x.getMessage() for x in caplog.records if "look 1 reached" in x.getMessage()]
    assert len(lines) == 1, lines
    status = build_report(conn).status
    assert lines[0] == (f"premarket: look 1 reached (n=30), status {status}; "
                        "run scripts/premarket_report.py")

    line = boot_line(conn, et(18, 0))
    assert "n=30/45" in line and f"status {status}" in line
    assert line.startswith(f"premarket: rule {pm.RULE_VERSION}, next call window "
                           "09:25-09:30 ET on 2026-09-29")
    view = build_view(conn, et(18, 0))
    assert view.look_banner == f"Look 1 reached 2026-09-28: {status}"
    assert view.watch_only is True
    assert view.never_trades == "Never places, sizes or blocks a trade."

    # The 31st graded call, the next morning, does not repeat look 1's line.
    tue = dt.date(2026, 9, 29)
    p2 = Providers(quote_fn=lambda at: gap_quote(gap=0.008, at=at - dt.timedelta(seconds=30),
                                                 day=tue),
                   bars=BarsRead(minute_series(session_for(tue)), SOURCE))
    r2 = recorder(conn, p2)
    with caplog.at_level(logging.WARNING, logger="tbot.learning.premarket"):
        r2.run(et(9, 25, day=tue))
        r2.run(et(9, 46, day=tue))
        r2.run(et(9, 47, day=tue))
    assert build_report(conn).graded_calls == 31
    lines = [x.getMessage() for x in caplog.records if "look 1 reached" in x.getMessage()]
    assert len(lines) == 1, lines


def test_the_boot_line_names_an_unreadable_ledger_instead_of_an_empty_one(tmp_path):
    """Unknown is not zero: a ledger that cannot be read is not "n=0/30"."""
    conn = make_db(tmp_path)
    conn.execute("DROP TABLE premarket_call")
    line = boot_line(conn, et(10, 0))
    assert "unreadable" in line and "n=0" not in line
    assert build_report(conn) is None
    assert build_view(conn, et(10, 0)).read_error


def test_the_view_states_today_from_the_rows_and_the_calendar(tmp_path):
    conn = make_db(tmp_path)
    states = {}
    for label, at in (("before", et(8, 0)), ("window", et(9, 26)),
                      ("silent", et(9, 40))):
        states[label] = build_view(conn, at).today
    assert states["before"].state == "before_window"
    assert states["window"].state == "in_window"
    assert (states["silent"].state, states["silent"].warning) == ("silent", True)
    assert build_view(conn, et(9, 40, day=dt.date(2026, 7, 3))).today.state == "no_session"

    recorder(conn, Providers(quote=gap_quote())).run(et(9, 25))
    today = build_view(conn, et(9, 40)).today
    assert (today.state, today.call, today.final) == ("called", "up", True)
    assert today.grade_state == "not_yet_due" and today.reason_words
    unknown = next(i for i in today.inputs if i.name == "zero_gamma_level")
    assert unknown.value is None and unknown.usable is False   # unknown, never 0
    assert build_view(conn, et(9, 40)).never_trades == lp.WATCH_ONLY_SENTENCE
