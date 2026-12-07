"""The multi-timeframe rule against R-D's reference, on the bot's own recorded bars (G-A, 6 Dec 2026).

The fixture (`tests/fixtures/multi_tf/`) holds the Webull 1-minute bars of 28 Sep to 4 Dec 2026 with each bar's `final_at`, a copy of
R-D's PURE functions (`rd_reference/rd_reference.py`) and the pinned fires (`fires.json`). Nothing here reads the live folder.

**What is measured, and what is not.**
- The indicators (EMA seeded by an SMA, MACD(12,26,9) histogram, Wilder RSI(14), 180-bar warm-up) equal R-D's within 1e-9 for 1, 5 and
  15 minutes (and 10 and 30), on the whole recorded series.
- The window: R-D runs the indicators over the whole series since the first session. The bot runs them over the 20 most recent usable
  prior sessions plus today. Over every session that has 20 usable priors, the two give the same sign everywhere and agree within 1e-9
  for 1, 5 and 15 minutes (the 30-minute view is display only and is not held to 1e-9).
- The fires: the rule, run POINT IN TIME (a bar counts only when its `final_at` is at or before the decision time) with D2 INJECTED as
  "middle", fires on exactly the days and minutes pinned in `fires.json`, which come from the reference rule run the same way.
- **Live D2 is never parity-checked on recorded days.** D2 needs about 271 daily closes; for these sessions that reaches into the
  sealed year (17 Sep 2025 to 16 Sep 2026), which is not read. D2 is an argument of `evaluate` and every test injects it. R-D's own
  published list for the recent period is "partial" for the same reason (the D5a part only).
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys

import numpy as np
import pytest

from tbot.compute import indicators as ind
from tbot.data.bars import Bar
from tbot.paper_trading.compute import multi_tf_rule as R
from tests import _multi_tf_support as H

REF_PATH = H.FIX / "rd_reference" / "rd_reference.py"
FIRES = json.loads((H.FIX / "fires.json").read_text())


@pytest.fixture(scope="module")
def ref():
    spec = importlib.util.spec_from_file_location("rd_reference_copy", REF_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["rd_reference_copy"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def S(ref):
    return ref.load_sessions()


def _key(d: dt.date) -> str:
    return d.isoformat()


def _fires_by_replay(**kw) -> dict:
    out = {}
    for day in H.days():
        r = H.replay_day(day, **kw)
        if r:
            t, v = r[0]
            out[_key(day)] = [H.hhmm(t), v.side_name]
    return out


# ------------------------------------------------------------------------------------------ the fixture
def test_the_fixture_holds_only_the_recorded_days():
    bars, sessions = H.fixture()
    assert len(sessions) == 49 and min(sessions) == dt.date(2026, 9, 28) and max(sessions) == dt.date(2026, 12, 4)
    assert sum(len(v) for v in bars.values()) == 18526
    assert not list(H.FIX.glob("*.npz")) and not list(H.FIX.glob("*tape*"))
    for day, rows in bars.items():                               # regular hours only, final_at after the bar's own minute
        o, c = sessions[day]
        assert all(o <= b.ts < c and fin >= b.ts for b, fin in rows)
    # the two sessions R-D calls unusable: 28 Sep has no 09:30 bar, 4 Dec has 44 minutes missing
    assert R.session_complete(H.final_bars(dt.date(2026, 9, 28)), *sessions[dt.date(2026, 9, 28)]) is False
    assert R.session_complete(H.final_bars(dt.date(2026, 12, 4)), *sessions[dt.date(2026, 12, 4)]) is False
    usable = [d for d in H.days() if R.session_complete(H.final_bars(d), *sessions[d])]
    assert len(usable) == 47


def test_the_reference_copy_is_pure_and_pinned():
    text = REF_PATH.read_text()
    assert "e512bc8454adc86b116bb95212404256cd19203355dd6028ec09c6264a28d532" in text          # sha256 of R-D's rd_lib.py
    assert "bef3859b4fcd4c7cfcd3fb3bff2ccc15ca9ea5a3c79b9b712696aefcf696320b" in text          # sha256 of PREREG.md
    for banned in ("/Users/", ".trading-bot", "import engine", "import proxy", "from engine", "from proxy", "research-2s", "docs/audit",
                   "glob(", "mcal", "pandas_market_calendars", "requests", "httpx", "urllib"):
        assert banned not in text, banned
    assert "from tbot" not in text and "import tbot" not in text


def test_the_reference_reproduces_r_d_s_published_list(ref, S):
    """R-D's F2 partial list (20 trades in 47 usable sessions; his `cands_webull.npz` F4 side and `labels_webull.csv` D5a, compared
    by `make_reference_fires.py` when it ran) is reproduced by the copied functions on the fixture: hindsight, D5a exact."""
    hind = ref.hindsight_fires(S)
    exact = ref.d5a_exact(S)
    got = {}
    for i, d in enumerate(S["dates"]):
        d = int(d)
        if d in hind and exact[i] not in (None, "narrow"):
            got[f"{d // 10000}-{(d // 100) % 100:02d}-{d % 100:02d}"] = [f"{hind[d][0] // 60:02d}:{hind[d][0] % 60:02d}",
                                                                          "call" if hind[d][1] > 0 else "put"]
    assert got == FIRES["rd_published_f2_partial"] and len(got) == 20


def test_the_pinned_lists_differ_from_r_d_s_published_list_by_one_stale_day():
    pub, exact, f2d = (FIRES[k] for k in ("rd_published_f2_partial", "pit_exact", "pit_f2d"))
    # R-D's list is hindsight. Point in time, 27 Oct is lost: its signal bar (10:30) was final at 19:18 ET, the bot was not running.
    assert set(pub) - set(exact) == {"2026-10-27"} and set(exact) <= set(pub)
    assert set(pub) - set(f2d) == {"2026-10-27"} and set(f2d) <= set(pub)
    assert all(pub[d] == exact[d] for d in exact)
    # F2-d changes no fire on the recorded days: 47 sessions, the only unusable ones are 28 Sep and 4 Dec, and 4 Dec is the last day
    assert exact == f2d and len(f2d) == 19


# ------------------------------------------------------------------------------------------ indicators and bars
@pytest.mark.parametrize("k", [1, 5, 10, 15, 30])
def test_the_indicators_disagreed_with_r_d_s_reference(ref, S, k):
    B = ref.tf_bars(S, k)
    I = ref.tf_hist_rsi(B)                                           # noqa: E741
    sessions = H.fixture()[1]
    closes = []
    for i, day in enumerate(H.days()):
        if not S["usable"][i]:
            continue
        o, c = sessions[day]
        mine = R.tf_bars(H.final_bars(day), o, c, k, None)
        base = B["off"][i]
        nb = len(mine)
        for field, name in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close")):
            assert [getattr(b, name) for b in mine] == B[field][base:base + nb].tolist(), (day, k, name)
        closes += [b.close for b in mine]
    assert len(closes) == len(B["c"])
    macd = ind.macd(closes).histogram
    rsi = ind.rsi(closes)
    n_defined = 0
    for mine, theirs in ((macd, I["hist"]), (rsi, I["rsi"])):
        assert [x is None for x in mine] == np.isnan(theirs).tolist()
        pairs = [(a, b) for a, b in zip(mine, theirs, strict=True) if a is not None]
        n_defined += len(pairs)
        assert max(abs(a - b) for a, b in pairs) <= 1e-9
    assert n_defined > 0
    assert all((a > 0) == (b > 0) and (a < 0) == (b < 0) for a, b in zip(macd, I["hist"], strict=True) if a is not None)
    assert all((a > 50) == (b > 50) and (a < 50) == (b < 50) for a, b in zip(rsi, I["rsi"], strict=True) if a is not None)


def test_the_warm_up_window_changed_a_decision(ref, S):
    """R-D's indicators run over the whole series; the bot's run over the 20 most recent usable prior sessions plus today. Over
    every session with 20 usable priors: no sign disagreement of the histogram, no side-of-50 disagreement of RSI, and values
    within 1e-9, for 1, 5 and 15 minutes. (The reviewer measured 0 disagreements and 2.1e-14 on 27 sessions.)"""
    sessions = H.fixture()[1]
    usable = [i for i in range(len(S["dates"])) if S["usable"][i]]
    bars_by_k = {k: ref.tf_bars(S, k) for k in (1, 5, 15, 30)}
    infos = {k: ref.tf_hist_rsi(bars_by_k[k]) for k in bars_by_k}
    counts = {k: 0 for k in bars_by_k}
    worst = {k: 0.0 for k in bars_by_k}
    disagree = {k: 0 for k in bars_by_k}
    sessions_compared = 0
    for pos, i in enumerate(usable):
        if pos < 20:
            continue
        sessions_compared += 1
        today = H.days()[i]
        priors = [H.days()[j] for j in usable[pos - 20:pos]]
        for k in bars_by_k:
            closes = []
            for d in (*priors, today):
                o, c = sessions[d]
                closes += [b.close for b in R.tf_bars(H.final_bars(d), o, c, k, None)]
            nb = len(R.tf_bars(H.final_bars(today), *sessions[today], k, None))
            h = ind.macd(closes).histogram[-nb:]
            r = ind.rsi(closes)[-nb:]
            base = bars_by_k[k]["off"][i]
            hf = infos[k]["hist"][base:base + nb]
            rf = infos[k]["rsi"][base:base + nb]
            for a, b in ((h, hf), (r, rf)):
                assert [x is None for x in a] == np.isnan(b).tolist()
            for x, y in zip(h, hf, strict=True):
                counts[k] += 1
                worst[k] = max(worst[k], abs(x - y))
                disagree[k] += (x > 0) != (y > 0) or (x < 0) != (y < 0)
            for x, y in zip(r, rf, strict=True):
                worst[k] = max(worst[k], abs(x - y))
                disagree[k] += (x > 50) != (y > 50) or (x < 50) != (y < 50)
    assert sessions_compared == 27
    assert counts[1] > 10000 and counts[5] > 2000 and counts[15] > 600       # the reviewer: 10,350 / 2,070 / 690 bars on 27 sessions
    for k in (1, 5, 15):
        assert disagree[k] == 0, k
        assert worst[k] <= 1e-9, (k, worst[k])
    assert disagree[30] == 0                              # the 30-minute view is display only: no 1e-9 claim, only the signs


def test_the_readings_of_a_candidate_equal_the_reference_values(ref, S):
    """At each pinned fire the verdict's close, histogram and RSI for 1, 5 and 15 minutes equal the reference's values for that bar
    (R-D's whole-series values: within 1e-9; the close exactly)."""
    for day_s, (hhmm, side) in FIRES["pit_f2d"].items():
        day = dt.date.fromisoformat(day_s)
        r = H.replay_day(day)
        assert r and H.hhmm(r[0][0]) == hhmm
        v = r[0][1]
        i = H.days().index(day)
        for reading in v.readings:
            k = reading.k
            B = ref.tf_bars(S, k)
            I = ref.tf_hist_rsi(B)                        # noqa: E741
            m = ((r[0][0] - H.fixture()[1][day][0]) // H.MIN) // k - 1
            idx = B["off"][i] + m
            assert reading.bar_end == H.fixture()[1][day][0] + (m + 1) * k * H.MIN
            assert reading.close == B["c"][idx]
            assert abs(reading.macd_hist - I["hist"][idx]) <= 1e-9
            assert abs(reading.rsi - I["rsi"][idx]) <= 1e-9
            assert reading.passed
        assert (v.side_name, v.reason) == (side, "candidate")


# ------------------------------------------------------------------------------------------ the fires
def test_the_rule_fired_on_other_days_than_the_pinned_list():
    """The rule, fed live `Bar` objects (ts = the bar's OPEN) point in time, gives exactly the pinned F2-d fires: the same days, the
    same minute (the END of the bar that fired), the same side. D2 injected as "middle"."""
    got = _fires_by_replay()
    assert got == FIRES["pit_f2d"]
    assert len(got) == 19 and "2026-10-27" not in got


def test_the_pinned_fires_fire_in_the_reference_too(ref, S):
    """Positives only (the whole reference replay takes minutes and is run by `make_reference_fires.py`): at each pinned minute
    the reference rule, run point in time on the bars final by the decision time, fires with the pinned side."""
    for kind in ("pit_exact", "pit_f2d"):
        for day_s, (hhmm, side) in FIRES[kind].items():
            day = dt.date.fromisoformat(day_s)
            i = H.days().index(day)
            t_end = int(hhmm[:2]) * 60 + int(hhmm[3:])
            e = t_end - 570
            d_time = S["F"][i, e - 1]
            assert not np.any(S["F"][i, e:] <= d_time)
            assert ref.pit_fire(S, i, t_end, d_time) == (1 if side == "call" else -1)


def test_a_bar_shifted_by_one_minute_gave_the_same_fires():
    """The replay must be able to tell a one-bar shift. Bars go in with ts = the bar's OPEN and t is the bar's END; at each pinned fire
    the same rule on the bars up to the PREVIOUS minute does not pass, and with the open's clock moved one minute from the bars (the
    mapping error) it never reaches a candidate. 10 or more of the fires sit exactly on a 15-minute bar close and 17 or more on a
    5-minute one (R-D's list: 10 and 17 of 20), where a shifted bar changes a timeframe bar."""
    on15 = on5 = 0
    for day_s, (hhmm, _side) in FIRES["pit_f2d"].items():
        day = dt.date.fromisoformat(day_s)
        o, c = H.fixture()[1][day]
        mins = int(hhmm[:2]) * 60 + int(hhmm[3:]) - 570
        on15 += mins % 15 == 0
        on5 += mins % 5 == 0
        bars = [(b, f) for b, f in H.fixture()[0][day]]
        t = o + mins * H.MIN
        fin = next(f for b, f in bars if b.ts + H.MIN == t)
        today = tuple(b for b, f in bars if f <= fin)
        priors = H.priors_at(day, fin)
        assert R.evaluate(today, priors, o, c, fin, "middle").passed
        earlier = tuple(b for b in today if b.ts + H.MIN < t)
        assert not R.evaluate(earlier, priors, o, c, fin - H.MIN, "middle").passed
        shifted = tuple(Bar(b.ts + H.MIN, b.open, b.high, b.low, b.close, b.volume) for b in today)
        assert R.evaluate(shifted, priors, o, c, fin + H.MIN, "middle").reason != "candidate"
    assert on15 >= 8 and on5 >= 15, (on15, on5)


def test_a_prior_set_fixed_at_the_open_gives_the_same_fires_as_one_read_each_cycle():
    """The wiring fixes the day's prior sets at the open. The bars of earlier sessions were final long before, so fixing them at the
    open (the same SessionBars for the whole day) changes no fire."""
    for day_s in ("2026-11-04", "2026-11-05", "2026-12-03"):
        day = dt.date.fromisoformat(day_s)
        o, c = H.fixture()[1][day]
        priors = [H.full_session(d) for d in H.days() if d < day]
        cycles = H.fixture()[0][day]
        first = None
        for bar, fin in cycles:
            t_end = bar.ts + H.MIN
            if t_end < o + 20 * H.MIN or t_end >= c - 30 * H.MIN:
                continue
            today = tuple(b for b, f in cycles if f <= fin)
            if max(b.ts for b in today) != bar.ts:
                continue
            if R.evaluate(today, priors, o, c, fin, "middle").passed:
                first = H.hhmm(t_end)
                break
        assert first == FIRES["pit_f2d"][day_s][0]


# ------------------------------------------------------------------------------------------ the seam
def test_live_d2_is_never_parity_checked_on_recorded_days():
    """D2 is an ARGUMENT. No setting, environment variable or file can reach it (a test seam only), the module computes none, and the
    fixture holds no daily closes. The sealed year is not read."""
    import ast

    src = (H.FIX.parents[2] / "src" / "tbot" / "paper_trading" / "compute" / "multi_tf_rule.py").read_text()
    imported = {n.module if isinstance(n, ast.ImportFrom) else a.name for n in ast.walk(ast.parse(src))
                if isinstance(n, (ast.Import, ast.ImportFrom)) for a in (n.names if isinstance(n, ast.Import) else [n])}
    assert not {m for m in imported if m and (m.split(".")[0] in {"os", "sys", "json", "pathlib", "sqlite3", "httpx"}
                                              or m.split(".")[:2] in (["tbot", "config"], ["tbot", "storage"]))}
    calls = {n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "") for n in ast.walk(ast.parse(src))
             if isinstance(n, ast.Call)}
    assert not calls & {"open", "getenv", "read_text", "write_text", "connect"}
    assert "environ" not in src
    assert not hasattr(R, "d2_label") and "d2_label" in R.evaluate.__code__.co_varnames
    assert not any("close" in p.name and "daily" in p.name for p in H.FIX.iterdir())
