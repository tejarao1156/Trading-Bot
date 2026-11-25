"""MONEY-FIGURES step 5 (plan row 30, E7 #70): the daily rule review printed a money figure with n, wins, net, a trade, the raw rows
and a noise word, and no standard error. ``DayMoney`` now keeps the dollars of each independent window (``own_values``,
``what_if_values``; ``None`` = not recorded, unknown), ``window_money`` pools them with the sessions as keys, and ``money_text`` appends
the SE (and, over several sessions, the one-sided 95% t bound and the session-clustered figures) from ``tbot.research.pnl_summary``.

**Not changed, on purpose:** ``BasisFigure`` (``money_event_detail`` writes ``dataclasses.asdict(BasisFigure)`` into the change ledger,
so its keys are the ledger's), the profit lock, the money verdict, the losing streak and the step choice. They read sums. Making them
read a bound is H4 (#105) and needs his word."""
from __future__ import annotations

import dataclasses

import pytest

from tbot.research import pnl_summary as ps
from tbot.research import rule_review as rr
from tbot.research import rule_review_record as rec
from tests.eod_review_fixture import prediction
from tests.test_daily_rule_review_rules import DAY, WINDOW, at
from tests.test_daily_rule_review_script import DAY as SCRIPT_DAY
from tests.test_daily_rule_review_script import _run, world  # noqa: F401  (a fixture)

DRIVE_WHAT_IF = "opening_drive_confidence_refused"


def _row(day, hour, *, pnl, rid):
    return prediction(at=at(day, hour, 0), rid=rid, signal=DRIVE_WHAT_IF, risk_allowed=False, pnl=pnl, hold_h=1.0,
                      resolution="WIN" if pnl > 0 else "LOSS", refusing_rule="CONFIDENCE_BELOW_THRESHOLD")


def _rows(days):
    """Two non-overlapping one-hour windows a session. Dollars by session: [20, -10], [30, 40], [-50, 5]."""
    values = ((20.0, -10.0), (30.0, 40.0), (-50.0, 5.0))
    out, rid = [], 1
    for d, (a, b) in zip(days, values, strict=True):
        out += [_row(d, 10, pnl=a, rid=rid), _row(d, 12, pnl=b, rid=rid + 1)]
        rid += 2
    return out


def _sample(days):
    practice = rr.window_practice(_rows(days), WINDOW)
    return practice, rr.window_money(practice, "opening_drive", WINDOW)


# ------------------------------------------------------------------ the values travel with the sessions
def test_a_day_money_dropped_the_dollars_of_its_windows():
    day = WINDOW[-1]
    money = rr.day_money([_row(day, 10, pnl=20.0, rid=1), _row(day, 12, pnl=-10.0, rid=2)], "opening_drive", day)
    assert sorted(money.what_if_values) == [-10.0, 20.0] and money.own_values == ()
    assert money.what_if_n == 2 and sum(money.what_if_values) == pytest.approx(money.what_if_net)
    hand = rr.DayMoney("opening_drive", day, 0, 0, 0.0, 2, 1, 10.0)
    assert hand.own_values is None and hand.what_if_values is None, "a record built by hand holds no values: unknown, not empty"


def test_a_money_figure_of_the_review_was_printed_without_its_se():
    days = WINDOW[-3:]
    _practice, sample = _sample(days)
    assert sample.what_if.n == 6 and sample.what_if.net == pytest.approx(35.0)
    want = ps.summarize([20.0, -10.0, 30.0, 40.0, -50.0, 5.0], session_keys=[days[0]] * 2 + [days[1]] * 2 + [days[2]] * 2,
                        unit="window")
    text = rr.money_text(sample)
    assert ps.se_text(want) in text, text
    assert "SE $" in text and "lower bound" in text and "per window (one-sided 95%, t, 5 df)" in text, text
    assert "by session: SE" in text, "the lots of one session are not independent: the clustered SE is printed beside it"
    assert "what-if windows (modelled): n=6 independent, 4 wins, net +$35.00 before fees" in text, "the old words were changed"


def test_a_one_session_money_figure_got_an_se():
    day = WINDOW[-1]
    practice = rr.window_practice([_row(day, 10, pnl=20.0, rid=1), _row(day, 12, pnl=-10.0, rid=2)], [day])
    sample = rr.window_money(practice, "opening_drive", [day])
    text = rr.money_text(sample)
    assert "SE n/a (one session" in text, text
    assert "SE $" not in text, "a one-session figure printed an SE it cannot have"


def test_a_figure_with_no_recorded_values_gave_an_se():
    """A day record that holds no values (an older caller) is unknown: the line says "SE not recorded", never a guessed one."""
    day = WINDOW[-1]
    hand = rr.DayMoney("opening_drive", day, 0, 0, 0.0, 2, 1, 10.0, what_if_raw_n=2, what_if_raw_net=10.0)
    practice = {("opening_drive", day): rr.DayPractice("opening_drive", day, 0, 0, 0.0, 2, 1, 10.0, money=hand)}
    sample = rr.window_money(practice, "opening_drive", [day])
    assert sample.what_if_values is None
    assert "SE not recorded" in rr.money_text(sample), rr.money_text(sample)
    assert rr.window_money(practice, "opening_drive", [day]).what_if.n == 2, "the counts did not move"


def test_a_session_with_windows_and_no_values_hid_the_others_se():
    """One session with values and one without: the pooled values are unknown (a missing session is not an empty one)."""
    days = WINDOW[-2:]
    practice, _ = _sample(WINDOW[-3:])
    old = dataclasses.replace(practice[("opening_drive", days[0])].money, what_if_values=None)
    mixed = dict(practice)
    mixed[("opening_drive", days[0])] = dataclasses.replace(practice[("opening_drive", days[0])], money=old)
    sample = rr.window_money(mixed, "opening_drive", days)
    assert sample.what_if_values is None and "SE not recorded" in rr.money_text(sample)


# ------------------------------------------------------------------ what did NOT move
def test_the_basis_figure_gave_the_ledger_new_keys():
    """`money_event_detail` writes `dataclasses.asdict(BasisFigure)` into the change ledger: its keys are the ledger's."""
    assert [f.name for f in dataclasses.fields(rr.BasisFigure)] == ["n", "wins", "net", "raw_n", "raw_net"]
    _practice, sample = _sample(WINDOW[-3:])
    detail = rr.money_event_detail("money_ok", "x", WINDOW[-3:], sample, sample)
    assert set(detail["bases"]["what_if"]) == {"n", "wins", "net", "raw_n", "raw_net"}
    assert set(detail["bases"]["own"]) == {"n", "wins", "net", "raw_n", "raw_net"}


def test_the_money_json_had_no_se():
    _practice, sample = _sample(WINDOW[-3:])
    j = rec._sample_json(sample)
    want = ps.summarize([20.0, -10.0, 30.0, 40.0, -50.0, 5.0], session_keys=[WINDOW[-3]] * 2 + [WINDOW[-2]] * 2 + [WINDOW[-1]] * 2,
                        unit="window")
    assert j["se"] == round(want.se, 2) and j["lower"] == round(want.lower, 2) and j["summary"]["sessions"] == 3, j
    assert j["se"] != round(want.sd, 2), "the SE served is the SD"
    assert j["clean_sessions"] == 10 and len(j["sessions"]) == 10, "the existing session keys moved"
    assert j["what_if"]["summary"]["n"] == 6 and j["what_if"]["summary"]["se_sessions"] is not None
    assert j["own"]["summary"] is None or j["own"]["summary"]["n"] == 0
    assert j["text"] == rr.money_text(sample), "the JSON text and the day file text are two texts"
    day = WINDOW[-1]
    one = rr.window_money(rr.window_practice([_row(day, 10, pnl=20.0, rid=1), _row(day, 12, pnl=-10.0, rid=2)], [day]),
                          "opening_drive", [day])
    assert rec._sample_json(one)["se"] is None and "one session" in rec._sample_json(one)["se_why"]


# ------------------------------------------------------------------ the Kill-3 report in the day file
def _record(**kw):
    practice, sample = _sample(WINDOW[-3:])
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    drive = rec.StrategyDay("opening_drive", practice[("opening_drive", DAY)], (), rr.NoStep("opening_drive", "keep"), None,
                            rec.default_window(practice, "opening_drive", WINDOW), lock, sample)
    return rec.DayRecord(day=DAY, generated_at=at(DAY, 17, 20), finality=rr.Finality(True, ()), quality_text="q",
                         sessions=tuple(WINDOW), strategies=(drive,), ledger=(), verdicts={}, **kw)


def test_the_day_file_had_no_kill3_section():
    lines = ("Kill 3 (the operator's rule, #150): a report: it stops nothing, sets nothing:",
             "  - Same-day era: n=25 lots on 4 sessions; lower bound -$54.88 per lot (one-sided 95%, t, 24 df)")
    md = rec.render_markdown(_record(kill3_lines=lines))
    section = md[md.index("## 5. Paper"):md.index("## 5b.")]
    assert "Kill 3 (the operator's rule" in section and "lower bound -$54.88" in section, section
    assert all(line in md for line in lines), "the day file reworded the review's Kill-3 lines: they are two texts"
    js = rec.record_json(_record(kill3_lines=lines))
    assert js["kill3"] == list(lines)
    assert rec.record_json(_record())["kill3"] == [], "a record with no Kill-3 lines serves an empty list, not a missing key"


def test_the_day_file_and_the_review_printed_two_texts_for_the_kill3_line(world):  # noqa: F811
    """`run the checks` end to end on a small real-schema ledger: the day file's section 5 and its JSON carry the lines of
    `eod_review.kill3_lines` (one function, two callers), not a second text and not a missing section."""
    import json

    from tbot.research import eod_review as er

    _script, rc = _run(world)
    assert rc == 0
    out = world / "rules-daily"
    md = (out / f"{SCRIPT_DAY.isoformat()}.md").read_text()
    js = json.loads((out / f"{SCRIPT_DAY.isoformat()}.json").read_text())
    assert js["kill3"], "the day record carries no Kill-3 line"
    assert js["kill3"][0].startswith("Kill 3 (the operator's rule, #150"), js["kill3"]
    assert js["kill3"] in (er.kill3_lines([], SCRIPT_DAY), er.kill3_lines(None, SCRIPT_DAY)), "the day file's lines are not the review's"
    section = md[md.index("## 5. Paper"):md.index("## 5b.")]
    assert all(line in section for line in js["kill3"]), section
