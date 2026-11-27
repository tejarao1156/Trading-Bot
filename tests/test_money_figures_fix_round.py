"""MONEY-FIGURES fix round (25 Nov 2026), after the adversarial review (MERGE AFTER FIXES). Every test here failed on the first build.

1. BLOCKING. The three header chips drew `n, net, SE, by-session SE` on their FACE and the header wrapped to three rows at 1440
   (height 108 against 77 at the base; `tests/test_the_page_fits_the_screen.py` failed). The faces are the base text again; the SE
   sits in the chip's title, the Home block and the days note.
2. ONE reading. The SE served is the SE of the per-lot MEAN, and the page printed it beside a SUM with no unit, so a lower bound
   could sit above its own net ("net -$285.28 ... lower bound -$54.88"). Every surface now says "mean +$x a lot, SE $y" and "lower
   bound $z per lot".
3. The daily review read the Kill-3 parameter version from a connection it had already closed, so the row always said "could not be
   read".
Plus the test gaps the review found (D, E, G, H, J, P, Q, T3).

Dashboard layout C, group 1 (26 Nov 2026): the header keeps one money chip (today). The week and all-time chips left it; the money line
(`#home-today`) holds both. The tests below read the day chip where they read a chip, and the week and all-time CELLS of the money line
(`renderHomeFigures`) where they read the other two chips: a cell's face is its text, its title is every `title=` of the cell.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import re

import pytest

from tbot.learning import tier_promotion as tp
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import pnl_summary as ps
from tbot.research import rule_review as rr
from tbot.research import rule_review_record as rec
from tbot.storage.db import connect
from tbot.storage.roundtrips import _totals
from tests.eod_review_fixture import fixture_log
from tests.page_harness import js, run_page
from tests.test_daily_rule_review_script import CLOCK, _script, world  # noqa: F401  (a fixture)
from tests.test_daily_rule_review_script import DAY as SCRIPT_DAY
from tests.test_dashboard_render import INDEX
from tests.test_kill3_line import DAY_24, V4, _real_lots, _row, _trip
from tests.test_money_totals_on_the_page import MANY_SESSIONS, ONE_SESSION, _pnl, _window

SE_KEYS = ("mean", "se", "lower", "sessions", "se_sessions", "lower_sessions", "se_why")
ERA = [t for t in _real_lots() if t.opened_at.astimezone(ET).date() >= dt.date(2026, 11, 19)]


def _era_window() -> dict:
    flat = _totals(ERA)
    return _window(flat["trades"], flat["net"], **{k: flat[k] for k in SE_KEYS})


def _with_a_day(pnl: dict) -> dict:
    """The days note is drawn with the days table, so a payload with no day row draws no note."""
    pnl["by_day"] = [{"day": "2026-11-24", "trades": 6, "wins": 1, "gross": -425.0, "fees": 0.7, "net": -425.78, "tier": "recorded",
                      "tiers": ["recorded"], "se": None, "se_why": ONE_SESSION["se_why"]}]
    return pnl


def _render(tmp_path, pnl: dict) -> dict:
    return run_page(f"""
renderPnl({js(pnl)});
renderHomeFigures({{pl:{js(pnl)}, pos:[]}});
const cells=[...String(__els['home-today'].innerHTML).split('<div class="hfig">')].slice(1);
const cell=name=>cells.find(c=>c.includes('>'+name+' '))||'';
const text=h=>h.replace(/<[^>]*>/g,' ').replace(/&amp;/g,'&').replace(/\\s+/g,' ').trim();
const titles=h=>[...h.matchAll(/title="([^"]*)"/g)].map(m=>m[1]).join(' | ');
__out={{face:{{day:__els['c-pnl-day'].textContent, week:text(cell('This week')), all:text(cell('All time'))}},
        title:{{day:__els['c-pnl-day'].title, week:titles(cell('This week')), all:titles(cell('All time'))}},
        chips:{{week:__els['c-pnl-week'].textContent, all:__els['c-pnl-all'].textContent}},
        note:__els['daysnote'].textContent}};
""", tmp_path=tmp_path)


# ------------------------------------------------------------------------------------------ 1. the faces are the base text
BASE_FACES = {"day": "today: 3 closed -$150.00", "week": ("25 trades", "-$285.28"), "all": ("106 trades", "+$324.26")}


def test_a_chip_face_grew_a_suffix_and_the_header_wrapped_to_three_rows(tmp_path):
    """The day chip's face is `label: n word net`, as at the base: no SE, no mean, no "all strategies" on it. A longer face is what pushed
    the header to three rows (108 px against the cap of two rows, 77 px). The week and all time are cells of the money line now, with
    their n and net, and no chip of theirs is drawn."""
    full = _pnl(today=_window(3, -150.0, **ONE_SESSION), week=_era_window(), all_time=_window(106, 324.26, **MANY_SESSIONS))
    for label, pnl in (("every window carries an SE", full),
                       ("an older server serves none", _pnl(today=_window(3, -150.0), week=_window(25, -285.28),
                                                           all_time=_window(106, 324.26))),
                       ("only the reason is served", _pnl(today=_window(3, -150.0, se_why="one session: x", mean=-50.0),
                                                         week=_window(25, -285.28, se_why="one session: x", mean=-11.4),
                                                         all_time=_window(106, 324.26, se_why="one session: x", mean=3.0)))):
        out = _render(tmp_path, pnl)
        assert out["face"]["day"] == BASE_FACES["day"], f"{label}: {out['face']['day']}"
        for key in ("week", "all"):
            assert all(word in out["face"][key] for word in BASE_FACES[key]), f"{label}: {out['face'][key]}"
        assert out["chips"] == {"week": "", "all": ""}, f"{label}: a week or all-time chip is drawn in the header: {out['chips']}"


def test_the_se_moved_to_the_chip_title(tmp_path):
    """The SE is not gone: the title (and the Home block, and the days note) carries it, with the mean it belongs to."""
    out = _render(tmp_path, _pnl(today=_window(3, -150.0, **ONE_SESSION), week=_era_window(),
                                 all_time=_window(106, 324.26, **MANY_SESSIONS)))
    t, f = out["title"], out["face"]
    assert "mean +$3.06 a lot, SE ±$10.77" in f["all"] and "12 sessions" in f["all"] and "by session ±$16.30" in f["all"], f["all"]
    assert "lower bound -$14.70 per lot (one-sided 95%, t, 105 df" in t["all"], t["all"]
    assert "by session -$25.90 per lot (one-sided 95%, t, 11 df" in t["all"], t["all"]
    assert "SE n/a (one session)" in t["day"], t["day"]
    assert "mean -$11.41 a lot, SE ±$25.41" in f["week"] and "lower bound -$54.88 per lot" in t["week"], (f["week"], t["week"])
    assert "a reading, not a finding" in t["all"], t["all"]


def test_the_all_time_chip_pooled_four_strategies_and_said_so_nowhere(tmp_path):
    """The all-time total pools every strategy that ever closed a lot. The all-time cell says so under its name ("every strategy that
    closed a lot") and the days note says "all strategies" (and neither the day chip nor the week cell does)."""
    out = _render(tmp_path, _with_a_day(_pnl(today=_window(3, -150.0, **ONE_SESSION), week=_era_window(),
                                              all_time=_window(106, 324.26, **MANY_SESSIONS))))
    assert "every strategy that closed a lot" in out["face"]["all"], out["face"]["all"]
    assert "every strategy" not in out["face"]["week"] and "every strategy" not in out["title"]["day"]
    assert "all strategies" in out["note"], out["note"]
    assert "all strategies" not in out["face"]["day"], "the day chip's face is the base text"


def test_an_older_server_chip_said_nothing_about_its_missing_se(tmp_path):
    out = _render(tmp_path, _pnl(week=_window(6, -31.72)))
    assert "6 trades" in out["face"]["week"] and "-$31.72" in out["face"]["week"], out["face"]["week"]
    assert "SE not served" in out["face"]["week"], out["face"]["week"]


# ------------------------------------------------------------------------------------------ 2. ONE reading, a unit on every bound
BOUND = re.compile(r"(?:lower bound|by session) ([+-]\$[\d,]+\.\d\d)( per (?:lot|window|session))?")


def _every_bound_has_its_unit(text: str, unit: str, *, at_least: int = 1) -> None:
    found = BOUND.findall(text)
    assert len(found) >= at_least, f"expected at least {at_least} bound(s) in {text!r}"
    for amount, per in found:
        assert per == f" per {unit}", f"the bound {amount} has no unit ({per!r}): {text!r}"


def test_a_lower_bound_was_drawn_above_its_own_net_with_no_unit(tmp_path):
    """The era: net -$285.28 over 25 lots and a per-lot bound of -$54.88, which is HIGHER than the net. Without a unit the page and
    the review read as a lower bound above its own estimate. Each surface says what the SE and the bound are of."""
    lots = ERA
    summary = ps.summarize([t.net for t in lots], session_keys=[t.closed_on for t in lots], unit="lot")
    assert summary.total < summary.lower, "the fixture no longer shows the case it guards"
    # the leaf, the sentence of every review line
    _every_bound_has_its_unit(ps.summary_text(summary, fees="after fees"), "lot", at_least=2)
    # the page: the chip title and the days note
    out = _render(tmp_path, _with_a_day(_pnl(week=_era_window(), all_time=_era_window())))
    _every_bound_has_its_unit(out["title"]["week"], "lot", at_least=2)
    assert "mean -$11.41 a lot, SE ±$25.41" in out["note"], out["note"]
    # the end-of-day review's Kill-3 report
    _every_bound_has_its_unit("\n".join(er.kill3_lines(_real_lots(), DAY_24, version=V4)), "lot", at_least=6)
    # the daily review (windows)
    _every_bound_has_its_unit(rr._se_clause([(t.closed_on, t.net) for t in lots]), "window", at_least=2)
    # the stream table of the review: the SE stands with the mean it belongs to
    cell = er._se_cell(ps.summarize([t.net for t in lots], session_keys=[t.closed_on for t in lots], unit="window"))
    assert cell.startswith("mean -$11.41 a window, SE $25.41"), cell


def test_the_home_block_and_the_days_note_said_se_beside_a_sum(tmp_path):
    out = run_page(f"__out=figBlock('This week','x',{js(_era_window())},true);", tmp_path=tmp_path)
    assert "mean -$11.41 a lot, SE ±$25.41" in out, out
    one = run_page(f"__out=figBlock('Today','x',{js(_window(3, -150.0, **ONE_SESSION))},true);", tmp_path=tmp_path)
    assert "mean -$50.00 a lot, SE n/a (one session)" in one, one


def _sessions_summary(k: int) -> ps.PnlSummary:
    days = [dt.date(2026, 11, 2) + dt.timedelta(days=i) for i in range(k)]
    values, keys = [], []
    for i, d in enumerate(days):
        for j in range(3):
            values.append(10.0 + i + 3.0 * j)
            keys.append(d)
    return ps.summarize(values, session_keys=keys, unit="lot")


def test_the_too_few_sessions_words_changed_at_nine_and_ten():
    """The by-session figure of under 10 sessions is "too few to trust" (the leaf's own constant). Exactly 10 is not."""
    assert ps.TOO_FEW_SESSIONS == 10
    assert "too few to trust" not in ps.se_text(_sessions_summary(10))
    assert "9 sessions: too few to trust" in ps.se_text(_sessions_summary(9))
    assert "10 sessions: too few to trust" not in ps.se_text(_sessions_summary(10))


@pytest.mark.parametrize("sessions,few", [(9, True), (10, False), (4, True), (12, False)])
def test_the_page_drew_a_by_session_figure_of_a_few_sessions_as_if_it_were_sound(tmp_path, sessions, few):
    w = _window(40, 100.0, mean=2.5, se=3.0, lower=-2.5, sessions=sessions, se_sessions=4.0, lower_sessions=-4.1, se_why=None)
    out = _render(tmp_path, _pnl(week=w))
    home = run_page(f"__out=figBlock('This week','x',{js(w)},true);", tmp_path=tmp_path)
    for text in (out["title"]["week"], home):
        assert ("too few to trust" in text) is few, (sessions, text)


def test_the_page_too_few_sessions_number_is_the_leafs():
    html = INDEX.read_text(encoding="utf-8")
    m = re.search(r"const SE_TOO_FEW_SESSIONS\s*=\s*(\d+);", html)
    assert m and int(m.group(1)) == ps.TOO_FEW_SESSIONS, "the page's number for 'too few sessions' drifted from the leaf's"


def test_the_home_se_clause_reached_the_page_as_markup(tmp_path):
    """J: the SE clause and its title are drawn by `esc()`; a server string in the reason is text, never a tag."""
    hostile = "<img src=x onerror=alert(1)>"
    w = _window(3, -150.0, mean=-50.0, se=None, lower=None, sessions=1, se_sessions=None, lower_sessions=None, se_why=hostile)
    out = run_page(f"__out=figBlock('Today','x',{js(w)},true);", tmp_path=tmp_path)
    assert "<img" not in out and "&lt;img" in out, out


# ------------------------------------------------------------------------------------------ 3. the version row of Kill 3
def _spy_version(monkeypatch):
    seen: dict = {}
    real = er.kill3_lines

    def spy(trips, day, *, version=None, era_start=None):
        seen["version"] = version
        return real(trips, day, version=version, era_start=era_start)

    monkeypatch.setattr(er, "kill3_lines", spy)
    return seen


def test_the_daily_review_read_the_kill3_version_after_it_closed_the_connection(world, monkeypatch):  # noqa: F811
    """`run_day` closed its read-only connection in a `finally` and THEN asked it for `long_term`'s version, so the row always said
    "could not be read". One `long_term` lot and a `strategy_parameter_version` row (version 2, since 09:00 ET on the day) make the
    day file print the real version row."""
    import json

    conn = connect(world / "tbot.sqlite3")
    started = dt.datetime.combine(SCRIPT_DAY, dt.time(9, 0), tzinfo=ET)
    assert tp.bump_parameter_version(conn, "long_term", now=started, reason="a test bump") == 2
    conn.commit()
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.close()
    seen = _spy_version(monkeypatch)
    script = _script()
    real = script._read_learning_inputs
    lot = _trip(40.0, dt.datetime.combine(SCRIPT_DAY, dt.time(10, 0), tzinfo=ET),
                dt.datetime.combine(SCRIPT_DAY, dt.time(14, 0), tzinfo=ET))

    def one_lot(*args, **kwargs):                       # the real reads, on the real ledger; only the round trips are the test's
        learn = real(*args, **kwargs)
        learn.trips = [lot]
        return learn

    monkeypatch.setattr(script, "_read_learning_inputs", one_lot)
    rc = script.main(["--data-dir", str(world), "--log", str(fixture_log(world.parent))], now=CLOCK)
    assert rc == 0
    assert seen["version"] is not None and seen["version"][0] == 2 and seen["version"][1] == started.astimezone(dt.UTC), seen
    day = json.loads((world / "rules-daily" / f"{SCRIPT_DAY.isoformat()}.json").read_text())
    text = "\n".join(day["kill3"])
    assert "could not be read" not in text, text
    assert f"Parameter version 2 (since {SCRIPT_DAY:%d %b} 09:00 ET)" in text and "n=1 lot on 1 session" in text, text
    md = (world / "rules-daily" / f"{SCRIPT_DAY.isoformat()}.md").read_text()
    assert "Parameter version 2 (since" in md, "the day file and its JSON are two texts"


# ------------------------------------------------------------------------------------------ gaps of the review: D, E, P, Q
def _day_lots(day: dt.date, count: int, net, *, first_hour: float = 9.75, n0: int = 0):
    """`count` non-overlapping 20-minute lots on one Eastern day, 30 minutes apart; `net` is a number or a function of the index."""
    out = []
    for i in range(count):
        start = dt.datetime.combine(day, dt.time(9, 35), tzinfo=ET) + dt.timedelta(minutes=30 * i)
        value = net(i) if callable(net) else net
        out.append(_trip(value, start, start + dt.timedelta(minutes=20), n=(n0 + i) % 600))
    return out


def test_the_version_row_cut_its_lots_by_the_day_they_closed():
    """D: a lot opened before the version started and closed after it belongs to the OLD version (the order was struck before)."""
    started = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)                       # 10:00 ET
    crossing = _trip(-10.0, dt.datetime(2026, 11, 24, 9, 35, tzinfo=ET), dt.datetime(2026, 11, 24, 11, 0, tzinfo=ET), n=1)
    after = _trip(30.0, dt.datetime(2026, 11, 24, 10, 30, tzinfo=ET), dt.datetime(2026, 11, 24, 12, 0, tzinfo=ET), n=2)
    lines = er.kill3_lines([crossing, after], DAY_24, version=(4, started))
    row = _row(lines, "Parameter version 4")
    assert "n=1 lot on 1 session" in row and "net +$30.00 after fees" in row, row


def test_the_era_was_cut_on_the_utc_date_of_the_opening():
    """E: section 1 says the market's date is Eastern. A lot opened at 21:30 ET on 18 Nov is 02:30 UTC on 19 Nov: not the era."""
    # the ledger stamps are UTC: 02:30 UTC on 19 Nov is 21:30 ET on 18 Nov (an ET-aware stamp would read the same date either way)
    evening = _trip(-5.0, dt.datetime(2026, 11, 19, 2, 30, tzinfo=dt.UTC), dt.datetime(2026, 11, 19, 2, 50, tzinfo=dt.UTC), n=1)
    morning = _trip(20.0, dt.datetime(2026, 11, 19, 10, 0, tzinfo=ET), dt.datetime(2026, 11, 19, 10, 20, tzinfo=ET), n=2)
    lines = er.kill3_lines([evening, morning], dt.date(2026, 11, 19), version=None)
    era = _row(lines, "Same-day era")
    assert "n=1 lot on 1 session" in era and "net +$20.00 after fees" in era, era
    assert "n=2 lots" in _row(lines, "Every lot since"), "the evening lot is still one of every lot since the first"


def test_kill3_counted_the_n_over_every_lot_and_not_the_eras():
    """P: 25 lots of 39 are the same-day era, and the rule is read on the era: 'n = 25 of 60', not fired. The fixed 39 would be the
    sum of two strategies (overnight and same-day) and the 70 below would fire it."""
    text = "\n".join(er.kill3_lines(_real_lots(), DAY_24, version=V4))
    assert "n = 25 of 60 lots: Kill 3 has NOT fired (it needs 60 lots)" in text, text
    older = [t for d in range(9, 14) for t in _day_lots(dt.date(2026, 11, d), 8, -10.0, n0=d * 10)]            # 40 overnight-era lots
    era = [t for d in (19, 20, 23, 24) for t in _day_lots(dt.date(2026, 11, d), 8, lambda i: -20.0 - i % 5, n0=d * 10)][:30]
    lines = er.kill3_lines(older + era, DAY_24, version=None)
    row = next(x for x in lines if "Kill 3 on the same-day era" in x)
    assert "n = 30 of 60 lots" in row and "has NOT fired" in row and "HAS FIRED" not in row, row
    sixty = [t for d in (19, 20, 23, 24) for t in _day_lots(dt.date(2026, 11, d), 15, lambda i: -20.0 - i % 5, n0=d * 100)]
    fired = next(x for x in er.kill3_lines(sixty, DAY_24, version=None) if "Kill 3 on the same-day era" in x)
    assert "n = 60 of 60 lots" in fired and "Kill 3 HAS FIRED" in fired and "needs your word" in fired, fired


def _working_line(lots) -> str:
    return next(x for x in er.kill3_lines(lots, DAY_24, version=None) if "H4's \"working\" test" in x)


def test_the_working_test_read_or_for_and():
    """Q: 'working' needs a bound above zero AND 30 independent windows. Either alone is 'not working'."""
    days = (19, 20, 23, 24)
    plenty_up = [t for d in days for t in _day_lots(dt.date(2026, 11, d), 8, lambda i: 40.0 + i % 5, n0=d * 10)]       # 32 windows, up
    plenty_down = [t for d in days for t in _day_lots(dt.date(2026, 11, d), 8, lambda i: -(40.0 + i % 5), n0=d * 10)]
    few_up = [t for d in days for t in _day_lots(dt.date(2026, 11, d), 3, lambda i: 40.0 + i % 5, n0=d * 10)]          # 12 windows, up
    both = _working_line(plenty_up)
    assert "32 of 30 windows, bound above zero: working by that test" in both, both
    only_windows = _working_line(plenty_down)
    assert "32 of 30 windows, bound under zero: not working by that test" in only_windows, only_windows
    only_bound = _working_line(few_up)
    assert "12 of 30 windows, bound above zero: not working by that test" in only_bound, only_bound


def test_the_working_test_said_bound_unknown_zero():
    """N7: with no bound the line said 'bound unknown zero'. Unknown has no 'zero' after it."""
    one = _trip(5.0, dt.datetime(2026, 11, 24, 10, 0, tzinfo=ET), dt.datetime(2026, 11, 24, 10, 20, tzinfo=ET), n=1)
    line = _working_line([one])
    assert "bound unknown:" in line and "unknown zero" not in line, line


# ------------------------------------------------------------------------------------------ gaps of the review: G, T3
def _drive_sample(days):
    from tests.test_money_figures_rule_review import _sample

    return _sample(days)


def test_the_pooled_values_read_a_session_with_the_wrong_number_of_windows():
    """G: a session that recorded 1 dollar value for 2 independent windows is unknown (a shorter sample is not the sample)."""
    from tests.test_daily_rule_review_rules import WINDOW

    practice, _ = _drive_sample(WINDOW[-3:])
    first = ("opening_drive", WINDOW[-3])
    money = practice[first].money
    assert len(money.what_if_values) == money.what_if_n == 2
    short = dataclasses.replace(money, what_if_values=money.what_if_values[:1])
    mixed = {**practice, first: dataclasses.replace(practice[first], money=short)}
    sample = rr.window_money(mixed, "opening_drive", WINDOW[-3:])
    assert sample.what_if_values is None and "SE not recorded" in rr.money_text(sample), rr.money_text(sample)


def test_the_money_json_served_the_sd_as_the_se():
    """T3: the JSON's `se` is the SE of the mean, not the SD of the windows, and `lower` is the t bound."""
    from tests.test_daily_rule_review_rules import WINDOW

    _practice, sample = _drive_sample(WINDOW[-3:])
    j = rec._sample_json(sample)
    values = [20.0, -10.0, 30.0, 40.0, -50.0, 5.0]
    keys = [WINDOW[-3]] * 2 + [WINDOW[-2]] * 2 + [WINDOW[-1]] * 2
    want = ps.summarize(values, session_keys=keys, unit="window")
    assert j["se"] == round(want.se, 2) and j["lower"] == round(want.lower, 2), j
    assert j["se"] != round(want.sd, 2), "the SE is the SD"
    assert j["summary"]["se_sessions"] == round(want.se_sessions, 2) and j["summary"]["sd"] == round(want.sd, 2), j["summary"]
