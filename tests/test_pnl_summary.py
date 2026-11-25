"""MONEY-FIGURES (plan row 30, 25 Nov 2026): a money total on the page and in the review carried a count and no
standard error (E7 #70, V5 #112, INV-11 #164), and nothing computed the lower bound of Kill 3 (#150).

``tbot.research.pnl_summary`` is the ONE place that does the arithmetic: n, mean, SD, SE, a one-sided 95% lower bound
that is Student t with n - 1 degrees of freedom (never the normal value: the fixes file's -$28.10 and -$54.35 used a
multiplier of 1.690 that is right for neither sample), and the session-clustered SE of ``api._clustered_se`` (CR1). This
file pins the arithmetic on the 39 real ``long_term`` lots of 4 to 24 Nov 2026 (``tests/fixtures/pnl_summary_long_term_lots_2026_11_24.json``).
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import math
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tbot.research import pnl_summary as ps

FIXTURE = Path(__file__).parent / "fixtures" / "pnl_summary_long_term_lots_2026_11_24.json"
V2_START = dt.datetime(2026, 11, 19, 11, 18, 23, tzinfo=dt.UTC)


def _lots() -> list[dict]:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    out = []
    for row in data["lots"]:
        closed = dt.datetime.fromisoformat(row["closed_at"])
        out.append({**row, "opened": dt.datetime.fromisoformat(row["opened_at"]), "closed": closed,
                    "day": closed.astimezone(ET).date()})
    return out


def _all() -> ps.PnlSummary:
    lots = _lots()
    return ps.summarize([x["net"] for x in lots], session_keys=[x["day"] for x in lots], unit="lot")


def _era() -> ps.PnlSummary:
    lots = [x for x in _lots() if x["opened"] >= V2_START]
    return ps.summarize([x["net"] for x in lots], session_keys=[x["day"] for x in lots], unit="lot")


# ------------------------------------------------------------------ the arithmetic, pinned on the real lots
def test_the_lower_bound_used_the_normal_value_for_a_small_sample():
    """38 df: the t value is 1.686, not the normal 1.645, and not the 1.690 the fixes file used. The pinned figures are the
    brief's: -27.9869 on the 39 lots and -54.8825 on the 25 lots of the same-day era."""
    s, e = _all(), _era()
    assert (s.n, e.n) == (39, 25)
    assert s.total == pytest.approx(782.83, abs=1e-6) and s.mean == pytest.approx(20.0726, abs=1e-4)
    assert s.sd == pytest.approx(178.0186, abs=1e-4) and s.se == pytest.approx(28.5058, abs=1e-4)
    assert s.lower == pytest.approx(-27.9869, abs=5e-4), s.lower
    assert e.lower == pytest.approx(-54.8825, abs=5e-4), e.lower
    normal = s.mean - 1.6449 * s.se
    assert abs(s.lower - normal) > 1.0, "the bound is the normal one: a small sample needs the t value"
    assert abs(s.lower - (s.mean - 1.690 * s.se)) > 0.05, "the bound used the fixes file's multiplier of 1.690"
    # the crit value itself, on a sample small enough to do by hand: [0, 2] has mean 1, sd sqrt(2), se 1, t(0.95; 1 df) = 6.3138
    two = ps.summarize([0.0, 2.0])
    assert two.se == pytest.approx(1.0) and two.lower == pytest.approx(1.0 - 6.313752, abs=1e-5)


def test_the_se_treated_lots_of_one_day_as_independent():
    """The 39 lots close on 12 sessions, 3.25 lots a day, and Friday 20 Nov alone is 8 lots and +$768.94: lots of one day
    share one market. The clustered SE is the same CR1 formula `_clustered_se` always used; it is 1.5 times the per-lot SE."""
    s, e = _all(), _era()
    assert s.sessions == 12 and e.sessions == 4
    assert s.se_sessions == pytest.approx(42.8819, abs=1e-3) and s.lower_sessions == pytest.approx(-56.9384, abs=5e-3)
    assert e.se_sessions == pytest.approx(48.5108, abs=1e-3) and e.lower_sessions == pytest.approx(-125.5746, abs=5e-3)
    assert s.se_sessions > 1.4 * s.se, "the clustered SE is about 1.5 times the per-lot SE on these lots"
    # two sessions of three identical lots: per lot the SE would be 0.447; clustered it is 1.0 (the exit-arms test's own pin)
    keys = ["a", "a", "a", "b", "b", "b"]
    small = ps.summarize([1.0, 1.0, 1.0, 3.0, 3.0, 3.0], session_keys=keys)
    assert small.se_sessions == pytest.approx(1.0) and small.se == pytest.approx(math.sqrt(6 / 5) / math.sqrt(6))
    assert small.lower_sessions == pytest.approx(2.0 - 6.313752 * 1.0, abs=1e-4), "the clustered bound uses sessions - 1 df, not n - 1"


def test_a_single_session_block_got_a_standard_error_it_cannot_have():
    """A day's block (a Paper-tab block, a day's stream) is one session: its lots are not independent draws, so an SE
    computed over them would be small and false. It is withheld, and the reason is said (open question 3, default n/a)."""
    one = ps.summarize([10.0, -20.0, 30.0, 5.0], session_keys=[dt.date(2026, 11, 24)] * 4, unit="window")
    assert one.n == 4 and one.mean == pytest.approx(6.25) and one.sd is not None
    assert one.se is None and one.lower is None and one.se_sessions is None and one.lower_sessions is None
    assert one.sessions == 1
    assert "one session" in (one.se_why or ""), one.se_why
    text = ps.summary_text(one, fees="before fees")
    assert "SE n/a (one session" in text, text
    blob = json.dumps(ps.summary_json(one))
    assert '"se": null' in blob and "one session" in blob


def test_no_session_keys_given_is_not_one_session():
    """A caller that does not know the sessions gets the per-lot SE, said as such, and no clustered figure. It never gets a
    guessed one."""
    s = ps.summarize([1.0, 2.0, 3.0, 4.0])
    assert s.se is not None and s.sessions is None and s.se_sessions is None
    assert "not given" in (s.se_sessions_why or "")
    keyed = ps.summarize([1.0, 2.0, 3.0, 4.0], session_keys=["a", "a", None, "b"])
    assert keyed.se_sessions is None and "no session" in (keyed.se_sessions_why or ""), keyed.se_sessions_why


def test_a_net_under_2_se_was_labelled_a_finding():
    """No figure of the 39 lots is 2 SE from zero (t = 0.70), and the page must not turn a bound into a verdict. The summary
    holds no verdict key and no colour; under the floor it says "a reading, not a finding"; at the floor it says "measured",
    which is a statement about the sample size and never about the money."""
    s, e = _all(), _era()
    assert abs(s.mean / s.se) < 2 and abs(e.mean / e.se) < 2
    assert s.label == "measured" and e.label == "insufficient", (s.label, e.label)
    assert ps.summarize([5.0]).label == "insufficient"
    for text in (ps.summary_text(s, fees="after fees"), ps.summary_text(e, fees="after fees")):
        for word in ("significant", "proves", "edge", "works", "loses money", "profitable"):
            assert word not in text, f"the sentence turned a bound into a verdict: {word!r} in {text!r}"
    assert "a reading, not a finding" in ps.summary_text(e, fees="after fees")
    keys = set(ps.summary_json(s))
    assert not keys & {"verdict", "significant", "colour", "color", "pass", "fired"}, keys


def test_two_documents_gave_two_lower_bounds_for_one_sample():
    """`compute_metrics` already gives an interval for the same 39 lots: a two-sided 95% percentile bootstrap, (-37.70,
    +74.17). The new bound is -27.99 (one-sided 95%, t). Every figure names its method so the page never shows two bounds
    that look alike."""
    text = ps.summary_text(_all(), fees="after fees")
    assert "-$27.99 per lot (one-sided 95%, t, 38 df)" in text, text
    assert "-$56.94 per lot (one-sided 95%, t, 11 df)" in text, text
    assert "-37.70" not in text
    assert ps.METHOD_WORDS == "one-sided 95%, t"
    assert "t" in ps.summary_json(_all())["method"] and "one-sided" in ps.summary_json(_all())["method"]


def test_a_non_finite_pnl_became_a_zero():
    """Unknown is not zero (CLAUDE.md section 2): a lot with no recorded net, a NaN, an infinity, a boolean and a string are
    left out and counted, never summed as 0."""
    s = ps.summarize([10.0, float("nan"), None, float("inf"), True, "5", 20.0, -float("inf")])
    assert (s.n, s.skipped) == (2, 6), (s.n, s.skipped)
    assert s.total == pytest.approx(30.0) and s.mean == pytest.approx(15.0)
    assert "6 left out" in ps.summary_text(s, fees="before fees"), ps.summary_text(s, fees="before fees")
    empty = ps.summarize([])
    assert empty.n == 0 and empty.mean is None and empty.se is None and empty.lower is None, "no value is not a mean of 0"
    assert empty.label == "insufficient"
    assert "no lot" in ps.summary_text(empty, fees="after fees")


def test_one_value_had_a_standard_error():
    one = ps.summarize([42.0])
    assert one.n == 1 and one.mean == 42.0 and one.sd is None and one.se is None and one.lower is None
    assert "fewer than 2" in (one.se_why or "")


def test_a_sample_with_no_spread_had_no_lower_bound():
    flat = ps.summarize([5.0, 5.0, 5.0])
    assert flat.sd == 0.0 and flat.se == 0.0 and flat.lower == 5.0
    assert "no spread" in ps.summary_text(flat, fees="before fees")


# ------------------------------------------------------------------ one formula, one floor, nothing typed twice
def test_the_clustered_se_had_two_formulas():
    """`api._clustered_se` and the new helper must be one function: the exit-arms report and every money total read the
    same CR1 arithmetic."""
    from tbot.web import api

    cases = [{"a": [1.0, 1.0, 1.0], "b": [3.0, 3.0, 3.0]}, {"a": [1.0, 2.0], "b": [5.0], "c": [-3.0, 4.0, 1.0]},
             {"a": [1.0, 2.0]}, {}, {"a": [], "b": [2.0, 3.0]}]
    for case in cases:
        assert api._clustered_se(case) == ps.clustered_se(case), case
    src = ast.parse(Path(api.__file__).read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(src) if isinstance(n, ast.FunctionDef) and n.name == "_clustered_se")
    called = {c.func.id if isinstance(c.func, ast.Name) else getattr(c.func, "attr", None)
              for c in ast.walk(fn) if isinstance(c, ast.Call)}
    assert "clustered_se" in called and "sqrt" not in called, "api._clustered_se holds its own copy of the formula again"


def test_the_floor_was_typed_again():
    from tbot.research import metrics

    assert ps.FLOOR is metrics.MIN_SAMPLE or ps.FLOOR == metrics.MIN_SAMPLE
    tree = ast.parse(Path(ps.__file__).read_text(encoding="utf-8"))
    typed = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value in (30, 60) and not isinstance(n.value, bool)]
    assert not typed, f"a floor is typed in the leaf: {typed}"
    assert ps.summarize([1.0] * 29).label == "insufficient" and ps.summarize([1.0, 2.0] * 15).label == "measured"


def test_the_summary_json_changed_its_keys():
    """The served keys are fixed (a page reads them by name) and every dollar is rounded to the cent."""
    j = ps.summary_json(_all())
    assert set(j) == {"unit", "n", "skipped", "total", "mean", "sd", "se", "lower", "df", "sessions", "se_sessions", "lower_sessions",
                      "df_sessions", "label", "floor", "se_why", "se_sessions_why", "method"}, sorted(j)
    assert j["n"] == 39 and j["total"] == 782.83 and j["mean"] == 20.07 and j["se"] == 28.51 and j["lower"] == -27.99
    assert j["sessions"] == 12 and j["se_sessions"] == 42.88 and j["lower_sessions"] == -56.94
    assert j["df"] == 38 and j["df_sessions"] == 11 and j["floor"] == 30 and j["label"] == "measured"
    assert json.loads(json.dumps(ps.summary_json(ps.summarize([])))) is not None, "a summary of nothing must be valid JSON"
    assert ps.summary_json(ps.summarize([]))["mean"] is None


def test_the_shared_summary_named_a_strategy_or_a_venue():
    """The module holds no strategy name and no era: the caller decides which lots are one sample (the Kill-3 line does). A
    docstring may describe the lots it was built for; no code string may name one."""
    tree = ast.parse(Path(ps.__file__).read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    words = [n.value for n in ast.walk(tree)
             if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]
    for name in ("long_term", "opening_drive", "macd_rsi", "signal_desk", "webull"):
        assert not any(name in w for w in words), f"the leaf names a strategy or venue in code: {name}"
