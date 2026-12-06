"""F12 (24 Nov 2026): a fair-price benchmark in the daily report (modelled).

THE MISTAKE. The daily review judged a day against zero. A paper lot pays the spread and a fee before the stock moves, so the fair
expectation of the rule is NOT zero (R3: about -$21 to -$30 a lot for +15% / -20% / 15:40, modelled). A day of -$98 looked bad
against zero and sat close to its null; a day of +$769 looked like skill and sat about $900 above its null on a +2.6% trend
day. The report now prints, beside each lot's recorded net (after fees), a MODELLED null on a fairly priced option, its range over
four conventions, the break-even drift in the lot's favour and the drift that happened. It is a model: never added to a recorded
figure, never one point, never a verdict word.

The model is a deterministic grid (no random numbers: R3's Monte Carlo printed another cent after a numpy update). Each test is
named after a way this could have been built wrong. No network, no sleeping, no file outside ``tmp_path``.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import importlib.util
import json
import math
import os
import pathlib
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

import tbot.research.fair_price_null as fp
from tbot.compute.greeks import bs_price, implied_vol
from tbot.compute.timeto import years_to_expiry
from tbot.market_calendar import ET, session_for
from tbot.research import rule_review_record as rec

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "daily_rule_review.py"
DAY = dt.date(2026, 11, 23)
OCC = "TSLA261204C00400000"
PUT = "TSLA261204P00380000"
FILL = dt.datetime(2026, 11, 23, 10, 0, 20, tzinfo=ET)
FLATTEN = dt.datetime(2026, 11, 23, 15, 40, tzinfo=ET)


def _row(*, minutes_before=0.3, bid=5.10, ask=5.30, spot=385.0, age=3.0, carried=False, source="webull", fill=FILL):
    return fp.EntryRow(fill - dt.timedelta(minutes=minutes_before), bid, ask, spot, age, carried, source)


def _lot(*, occ=OCC, paid=5.30, qty=1, fees=1.30, net=-25.0, reason="long_term_stop", entry="default", fill=FILL, sold=None, why=None):
    if entry == "default":
        entry = _row(fill=fill)
    return fp.LotInput(occ, qty, fill, sold or fill + dt.timedelta(minutes=40), paid, fees, net, reason, entry, why)


def _inp(**over):
    """A self-consistent lot: the volatility is solved from a mid of 5.20 (a call), or of 4.00 (a put, strike 380), at spot 385."""
    right = over.get("right", "C")
    k = over.get("k", 400.0 if right == "C" else 380.0)
    t0 = years_to_expiry(FILL, dt.date(2026, 12, 4))
    iv = implied_vol(5.20 if right == "C" else 4.00, 385.0, k, t0, right)
    base = dict(s0=385.0, k=k, right=right, iv=iv, t0=t0, nmin=340, paid=5.30, half=0.10, target=0.15, stop=0.20, qty=1, fees=1.30)
    base.update(over)
    return base


# ------------------------------------------------------------------------------------------------ determinism and the grid
def test_the_null_changed_with_a_package_update():
    """No random numbers anywhere in the module: not ``random``, not ``numpy.random``, not ``default_rng``. The same input gives
    the same cents twice, and in any order of the lots."""
    tree = ast.parse(pathlib.Path(fp.__file__).read_text())
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            bad += [a.name for a in node.names if "random" in a.name.split(".")]
        elif isinstance(node, ast.ImportFrom) and node.module and "random" in node.module.split("."):
            bad.append(node.module)
        elif isinstance(node, ast.Attribute) and node.attr in ("default_rng", "RandomState", "rand", "randn", "standard_normal"):
            bad.append(node.attr)
    assert bad == [], bad
    lots = [_lot(), _lot(occ=PUT, paid=4.0, entry=_row(bid=3.9, ask=4.1, spot=385.0), reason="long_term_session_end")]
    kwargs = dict(target=0.15, stop=0.20, flatten_at=FLATTEN)
    first = fp.build_day(DAY, lots, **kwargs)
    again = fp.build_day(DAY, lots, **kwargs)
    reordered = fp.build_day(DAY, list(reversed(lots)), **kwargs)
    assert first == again == reordered
    assert fp._ev(_inp(), slip=0.0, convention="A", spread=1.0) == fp._ev(_inp(), slip=0.0, convention="A", spread=1.0)


@pytest.mark.parametrize("right", ["C", "P"])
def test_the_grid_disagreed_with_the_closed_form(right):
    """With no barrier and no slip the expected bid at the flatten equals an independent Gauss-Hermite integral of the same
    Black-Scholes price over the same lognormal law, within $0.05; the mass sums to 1 within 1e-9."""
    k = 400.0 if right == "C" else 380.0
    t0 = years_to_expiry(FILL, dt.date(2026, 12, 4))
    iv, nmin, s0, half = 0.55, 340, 385.0, 0.0
    mean_bid, mass = fp._expected_exit_bid(s0=s0, k=k, right=right, iv=iv, t0=t0, nmin=nmin, half=half)
    sigma = iv / math.sqrt(252 * 390)
    mu = nmin * (0.04 / (252 * 390) - 0.5 * sigma * sigma)
    sd = sigma * math.sqrt(nmin)
    nodes, weights = np.polynomial.hermite_e.hermegauss(120)
    t_end = t0 - nmin * 60.0 / (365.0 * 86400.0)
    values = np.array([bs_price(s0 * math.exp(mu + sd * z), k, t_end, iv, right) for z in nodes])
    closed = float((weights * values).sum() / weights.sum())
    assert abs(mean_bid - closed) < 0.05, (mean_bid, closed)
    assert abs(mass - 1.0) < 1e-9, mass


@pytest.mark.parametrize("right, k", [("C", 400.0), ("P", 380.0)])
def test_the_grid_was_too_coarse(right, k):
    """The step of 0.35 sigma gives a lot's expected net within $0.25 of a step of 0.18."""
    inp = _inp(right=right, k=k)
    coarse = fp._ev(inp, slip=0.0, convention="A", spread=1.0, step=fp.GRID_STEP)["ev"]
    fine = fp._ev(inp, slip=0.0, convention="A", spread=1.0, step=0.18)["ev"]
    assert abs(coarse - fine) < 0.25, (coarse, fine)


def test_the_walk_lost_mass_to_the_barriers():
    """Everything that leaves is accounted for: target, stop and flatten sum to 1, and P(flatten) is never negative."""
    out = fp._ev(_inp(), slip=0.0, convention="A", spread=1.0)
    assert abs(out["mass"] - 1.0) < 1e-9
    assert out["p_target"] + out["p_stop"] + out["p_flatten"] == pytest.approx(1.0, abs=1e-9)
    assert min(out["p_target"], out["p_stop"], out["p_flatten"]) >= 0.0


R3_DIR = pathlib.Path("/private/tmp/claude-501/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/"
                      "bac5f3c9-f843-4f92-9562-e6d5652e3ae0/scratchpad/research-1124/work-R3")


@pytest.mark.skipif(not (R3_DIR / "task_mc.pkl").exists(), reason="R3's pickles are not on this machine")
def test_the_grid_did_not_reproduce_the_monte_carlo_of_r3():
    """Data test: the grid reproduces R3's ``ev_base`` per lot within $2.5 (measured: the largest difference is $1.77)."""
    import pandas as pd
    t1 = pd.read_pickle(R3_DIR / "task1.pkl")
    b2 = pd.read_pickle(R3_DIR / "task1b.pkl")
    mc = pd.read_pickle(R3_DIR / "task_mc.pkl")
    t1["iv0"] = b2.iv0_impl.values
    diffs = []
    for r in t1.itertuples():
        t0 = pd.Timestamp(f"{r.date} {r.entry_et}", tz=ET)
        flat = pd.Timestamp(f"{r.date} 15:40:00", tz=ET)
        nmin = max(int((flat - t0).total_seconds() // 60), 1)
        e = pd.Timestamp(f"{r.expiry} 16:00", tz=ET).tz_convert("UTC")
        t_years = max((e - t0.tz_convert("UTC")).total_seconds(), 3600.0) / (365 * 86400.0)
        inp = dict(s0=r.S0, k=r.K, right=r.right, iv=r.iv0, t0=t_years, nmin=nmin, paid=r.paid, half=(r.bookask - r.bookbid) / 2,
                   target=0.15, stop=0.20, qty=1, fees=0.13)
        diffs.append(abs(fp._ev(inp, slip=0.05, convention="A", spread=1.0)["ev"] - float(mc[mc.n == r.n].iloc[0].ev_base)))
    assert len(diffs) == 19 and max(diffs) < 2.5, max(diffs)


# ------------------------------------------------------------------------------------------------ the model's inputs
def test_the_null_was_priced_off_the_vendor_iv():
    """The model's volatility is solved from the entry MID, so the model mid at the entry equals the book mid within 1e-6. The
    book row carries no vendor IV and the module reads none."""
    row = _row(bid=5.10, ask=5.30, spot=385.0, minutes_before=0.5)
    res = fp.compute_lot(_lot(entry=row), target=0.15, stop=0.20, flatten_at=FLATTEN)
    assert res.known and res.iv is not None
    t_snapshot = years_to_expiry(row.snapshot_ts, dt.date(2026, 12, 4))
    assert bs_price(385.0, 400.0, t_snapshot, res.iv, "C") == pytest.approx(5.20, abs=1e-6)
    assert "iv" not in {f.name for f in dataclasses.fields(fp.EntryRow)}


def test_a_put_read_the_drift_in_the_wrong_direction():
    """A drift in the lot's favour raises the lot's expected net for a call AND for a put; the realised drift of a falling stock
    is positive for a put and negative for a call."""
    call = _inp()
    put = _inp(right="P", k=380.0)
    for inp in (call, put):
        low = fp._ev(inp, slip=0.0, convention="A", spread=1.0, drift_pct=0.0)["ev"]
        high = fp._ev(inp, slip=0.0, convention="A", spread=1.0, drift_pct=1.0)["ev"]
        assert high > low, (inp["right"], low, high)
    t0 = dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET)
    closes = [(t0 + dt.timedelta(minutes=i), 400.0 - i) for i in range(-1, 120)]
    entered = t0 + dt.timedelta(minutes=1)
    until = t0 + dt.timedelta(minutes=61)
    assert fp.realised_drift(closes, side=-1, entered_at=entered, until=until) > 0
    assert fp.realised_drift(closes, side=+1, entered_at=entered, until=until) < 0


def test_the_breakeven_was_clipped_at_zero():
    """A lot bought BELOW the model's value has a positive null; its break-even is NEGATIVE, and it is printed as such."""
    for paid in (4.90, 5.00, 5.10):             # the model's bid is about 5.10, so each is already above water
        cheap = _inp(paid=paid, fees=0.0)
        assert fp._ev(cheap, slip=0.0, convention="A", spread=1.0)["ev"] > 0
        drift, why = fp.breakeven_drift(cheap)
        assert drift is not None and drift < 0 and why is None, (paid, drift, why)
        assert fp._ev(cheap, slip=0.0, convention="A", spread=1.0, drift_pct=drift)["ev"] == pytest.approx(0.0, abs=0.06)
    ordinary, _ = fp.breakeven_drift(_inp())
    assert ordinary is not None and ordinary > 0
    assert fp._ev(_inp(), slip=0.0, convention="A", spread=1.0, drift_pct=ordinary)["ev"] == pytest.approx(0.0, abs=0.06)


@pytest.mark.parametrize("root", [5.0, -2.0, 1.25])
def test_a_breakeven_the_secant_could_not_settle_was_dropped_or_clipped(monkeypatch, root):
    """On a strongly non-linear expected net the four secant steps do not reach $0.05; the bisection on [-3%, +6%] then finds
    the root (negative ones too), and never returns the secant's last guess or a clipped zero."""
    monkeypatch.setattr(fp, "_ev", lambda inp, *, slip, convention, spread, drift_pct=0.0, step=fp.GRID_STEP:
                        {"ev": 10.0 * (drift_pct - root) ** 3})
    drift, why = fp.breakeven_drift(_inp())
    assert why is None and drift == pytest.approx(root, abs=1e-4), (drift, why)


def test_a_breakeven_that_did_not_exist_was_printed_as_a_number():
    """No root between -3% and +6%: "not found", never a number."""
    hopeless = _inp(fees=100000.0)
    drift, why = fp.breakeven_drift(hopeless)
    assert drift is None and why is not None and why.startswith("not found"), (drift, why)
    res = fp.compute_lot(_lot(fees=100000.0), target=0.15, stop=0.20, flatten_at=FLATTEN)
    assert res.breakeven_pct is None and res.breakeven_usd is None and res.breakeven_why.startswith("not found")
    row = fp._lot_row(res)
    assert "not found" in row and "+0.00%" not in row


# ------------------------------------------------------------------------------------------------ the entry state
def test_a_stale_book_row_set_the_entry_state():
    """Newest usable row 4 minutes before the fill: no entry state, said with its age (limit 120 s)."""
    state, why = fp.entry_state([_row(minutes_before=4.0)], FILL)
    assert state is None and "4 min old" in why, why
    res = fp.compute_lot(_lot(entry=None, why=why), target=0.15, stop=0.20, flatten_at=FLATTEN)
    assert not res.known and "4 min old" in res.why and res.central is None
    fresh, _ = fp.entry_state([_row(minutes_before=1.9)], FILL)
    assert fresh is not None


def test_a_carried_book_row_set_the_entry_state():
    """A carried row is a copy of an older read; an unstamped one and a one-sided one are not entry states either."""
    for bad in (_row(carried=True), _row(age=None), _row(age=float("nan")), _row(age=-1.0), _row(bid=0.0), _row(ask=None),
                _row(bid=5.4, ask=5.3), _row(spot=None), _row(source="cboe")):
        state, why = fp.entry_state([bad], FILL)
        assert state is None and "no usable book row" in why, (bad, why)
    older_usable = _row(minutes_before=1.0, bid=5.0, ask=5.2)
    state, _ = fp.entry_state([older_usable, _row(minutes_before=0.2, carried=True)], FILL)
    assert state is older_usable, "the carried row was skipped, the older usable row used"


def test_a_book_row_with_no_carried_flag_was_refused():
    """The real book of 19 and 20 Nov holds ``carried`` on 7 of 374 rows (the flag came later) and names its source
    ``webull_chain``. Refusing every such row left every lot with no null (found on the real ledger); the brief's rule is "not
    carried": a row with no flag is used, and the day says so."""
    old = _row(carried=None, source="webull_chain", age=67.0)
    state, why = fp.entry_state([old], FILL)
    assert state is old and why is None
    res = fp.compute_lot(_lot(entry=old), target=0.15, stop=0.20, flatten_at=FLATTEN)
    assert res.known and res.entry_carried is None and res.entry_quote_age_s == 67.0
    day = fp.build_day(DAY, [_lot(entry=old)], target=0.15, stop=0.20, flatten_at=FLATTEN)
    text = " ".join(fp.render_lines(day))
    assert "carried flag is not recorded" in text
    clean = fp.build_day(DAY, [_lot()], target=0.15, stop=0.20, flatten_at=FLATTEN)
    assert "carried flag is not recorded" not in " ".join(fp.render_lines(clean))
    js = fp.to_json(day)["lots"][0]
    assert js["entry_carried"] is None and js["entry_quote_age_s"] == 67.0


def test_a_book_row_after_the_fill_set_the_entry_state():
    """The row used is at or before the fill: a later row (the lot's own effect on the book, or the future) is never used."""
    before = _row(minutes_before=0.5)
    after = dataclasses.replace(_row(minutes_before=0.0), snapshot_ts=FILL + dt.timedelta(seconds=5), bid=9.0, ask=9.2)
    state, _ = fp.entry_state([after, before], FILL)
    assert state is before
    state, why = fp.entry_state([after], FILL)
    assert state is None and "no book row of this contract at or before the fill" in why
    at_fill = dataclasses.replace(before, snapshot_ts=FILL)
    assert fp.entry_state([at_fill], FILL)[0] is at_fill, "a row stamped exactly at the fill is at or before it"


def test_the_null_used_a_stop_the_bot_was_not_running():
    """The stop and the target come from the settings read by the script, and the day says which it used."""
    lots = [_lot()]
    a = fp.build_day(DAY, lots, target=0.15, stop=0.20, flatten_at=FLATTEN)
    b = fp.build_day(DAY, lots, target=0.15, stop=0.15, flatten_at=FLATTEN)
    assert a.lots[0].central != b.lots[0].central and (a.stop, b.stop) == (0.20, 0.15)
    text = "\n".join(fp.render_lines(b))
    assert "stop -15%" in text and "target +15%" in text


# ------------------------------------------------------------------------------------------------ the script's reads
def _script():
    spec = importlib.util.spec_from_file_location("daily_rule_review_f12", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _trip(day=DAY, *, occ=OCC, hour=10, minute=0, sold=(10, 40), reason="long_term_stop", strategy="long_term", venue="webull",
          paid=5.30, qty=1, fees=1.30, net=-25.0):
    def at(h, m):
        return dt.datetime(day.year, day.month, day.day, h, m, 20, tzinfo=ET)
    return SimpleNamespace(occ_symbol=occ, venue=venue, why_bought={"strategy": strategy}, why_sold={"reason": reason},
                           opened_at=at(hour, minute), closed_at=at(*sold), closed_on=day, entry_price=paid, quantity=qty,
                           fees=fees, net=net)


def _book_rows(occ=OCC, fill=None, **kw):
    fill = fill or dt.datetime(2026, 11, 23, 10, 0, 20, tzinfo=ET)
    return {occ: [{"snapshot_ts": fill - dt.timedelta(seconds=20), "bid": kw.get("bid", 5.10), "ask": kw.get("ask", 5.30),
                   "spot": kw.get("spot", 385.0), "quote_age_s": 3.0, "carried": False, "source": "webull"}]}


SETTINGS = {"long_term_take_profit_fraction": 0.15, "long_term_stop_fraction": 0.15}


def test_the_null_held_past_the_flatten_time_on_a_half_day(tmp_path, monkeypatch):
    """Fri 27 Nov closes at 13:00: the flatten is 12:40, not 15:40."""
    script = _script()
    seen = {}
    real = fp.build_day

    def spy(*a, **k):
        seen["flatten_at"] = k["flatten_at"]
        return real(*a, **k)

    monkeypatch.setattr(script.fp, "build_day", spy)
    half = dt.date(2026, 11, 27)
    fill = dt.datetime(2026, 11, 27, 10, 0, 20, tzinfo=ET)
    script._fair_price(half, [_trip(half)], SETTINGS, tmp_path, session_for(half), _book_rows(fill=fill), None, tmp_path)
    assert seen["flatten_at"] == dt.datetime(2026, 11, 27, 12, 40, tzinfo=ET)
    script._fair_price(DAY, [_trip(DAY)], SETTINGS, tmp_path, session_for(DAY), _book_rows(), None, tmp_path)
    assert seen["flatten_at"] == dt.datetime(2026, 11, 23, 15, 40, tzinfo=ET)


def test_the_null_used_the_utc_date_for_the_flatten():
    """A lot closed at 02:00 UTC on the 24th is the 23rd's (21:00 ET): the day's lots are chosen on the Eastern date (section 1)."""
    script = _script()
    late = _trip(DAY)
    late.closed_at = dt.datetime(2026, 11, 24, 2, 0, tzinfo=dt.UTC)
    late.closed_on = late.closed_at.astimezone(ET).date()
    assert late.closed_on == DAY
    assert script._day_lots([late], DAY) == [late] and script._day_lots([late], dt.date(2026, 11, 24)) == []
    assert script._day_lots([_trip(venue="simulator"), _trip(strategy="opening_drive")], DAY) == []
    assert script._day_lots([_trip(dt.date(2026, 11, 18), occ=OCC)], dt.date(2026, 11, 18)) == [], "before the same-day regime"


def test_the_stop_and_target_were_read_from_a_constant(tmp_path):
    script = _script()
    out = script._fair_price(DAY, [_trip()], SETTINGS, tmp_path, session_for(DAY), _book_rows(), None, tmp_path)
    assert (out.stop, out.target) == (0.15, 0.15)
    assert script._fair_price(DAY, [_trip()], {}, tmp_path, session_for(DAY), _book_rows(), None, tmp_path) is None, \
        "no stop setting: unknown, not a default of 20%"


def test_the_release_flatten_was_not_said(tmp_path):
    """On the two days before a release the bot flattens 30 minutes before the close; the null does not model that and says so."""
    script = _script()
    eve = dt.date(2026, 12, 31)
    out = script._fair_price(eve, [], SETTINGS, tmp_path, session_for(eve), {}, None, tmp_path)
    assert out.flatten_note and "30 minutes before the close" in out.flatten_note, out.flatten_note
    plain = script._fair_price(DAY, [], SETTINGS, tmp_path, session_for(DAY), {}, None, tmp_path)
    assert plain.flatten_note is None


def test_a_book_that_could_not_be_read_was_a_lot_with_no_rows(tmp_path):
    """The option book unreadable: every lot is "the option book could not be read", not "no row"."""
    script = _script()
    out = script._fair_price(DAY, [_trip()], SETTINGS, tmp_path, session_for(DAY), None, "the book is gone", tmp_path)
    assert not out.lots[0].known and "could not be read" in out.lots[0].why and "the book is gone" in "\n".join(out.notes)


def test_the_book_was_read_for_every_contract_of_the_chain(tmp_path, monkeypatch):
    """The ONE filtered read passes ``occ_symbols``: never the whole chain (about 100 MB at peak for one contract)."""
    script = _script()
    captured = {}

    def fake(root, start, end, *, columns=None, occ_symbols=None):
        captured.update(occ=occ_symbols, columns=columns)
        import pandas as pd
        return pd.DataFrame({"snapshot_ts": [], "occ_symbol": []})

    import tbot.storage.option_book as ob
    monkeypatch.setattr(ob, "load_option_book", fake)
    book, _ = script._read_lot_book(tmp_path, DAY, [OCC, PUT, OCC])
    assert captured["occ"] == sorted({OCC, PUT}) and set(book) == {OCC, PUT}
    assert "bid" in captured["columns"] and "carried" in captured["columns"]
    book, why = script._read_lot_book(tmp_path, DAY, [])
    assert book == {} and why is None


# ------------------------------------------------------------------------------------------------ what the day prints
def _day(**over):
    lots = [_lot(), _lot(occ=PUT, paid=4.0, entry=_row(bid=3.9, ask=4.1), reason="operator_manual", net=12.0, fees=1.0)]
    kw = dict(target=0.15, stop=0.20, flatten_at=FLATTEN)
    kw.update(over)
    return fp.build_day(DAY, lots, **kw)


def test_a_modelled_figure_was_printed_without_the_word_modelled():
    day = _day()
    lines = fp.render_lines(day)
    rows = [line for line in lines if line.startswith("| modelled |")]
    assert len(rows) == len(day.lots) == 2
    assert lines[0].startswith("Modelled, not recorded")
    js = fp.to_json(day)
    assert js["basis"] == "modelled" and all(lot["basis"] == "modelled" for lot in js["lots"])
    assert any("Modelled, over" in line for line in lines)


def test_the_null_was_added_to_the_recorded_net():
    """The null and the recorded net are two columns and two sums. No figure is their sum, and the recorded sum is the recorded
    nets alone."""
    day = _day()
    assert day.recorded_sum == pytest.approx(-25.0 + 12.0)
    assert day.null_sum == pytest.approx(sum(r.central for r in day.lots))
    header = next(line for line in fp.render_lines(day) if line.startswith("| Basis |"))
    cells = [c.strip() for c in header.strip("|").split("|")]
    assert any("Recorded net" in c and "Null" not in c for c in cells) and any(c.startswith("Null net") for c in cells)
    assert not any("Recorded" in c and "Null" in c and "minus" not in c for c in cells)
    js = fp.to_json(day)["day"]
    forbidden = {round(day.recorded_sum + day.null_sum, 2)}
    assert not (forbidden & {v for v in js.values() if isinstance(v, int | float)} - {0.0})


def test_the_day_sentence_printed_a_plus_sign_before_below():
    """"The day is $18.45 below the modelled null": the amount carries no sign (the word says the direction), and a negative
    break-even in dollars is written -$2.50, not $-2.50."""
    day = _day()
    text = " ".join(fp.render_lines(day))
    assert "The day is $" in text and "is +$" not in text and "is -$" not in text
    res = dataclasses.replace(day.lots[0], breakeven_pct=-0.64, breakeven_usd=-2.5)
    assert "-0.64% (-$2.50)" in fp._lot_row(res) and "$-" not in fp._lot_row(res)


def test_a_day_was_called_skilled_on_the_sign_of_recorded_minus_null():
    """The sentence of the day always carries "insufficient" and uses no verdict word, above or below the null."""
    for stop in (0.20, 0.10):
        day = _day(stop=stop)
        text = " ".join(fp.render_lines(day))
        assert "insufficient" in text and "not a fill and not a forecast" in text
        for word in ("skill", "edge", "outperform", "beat the", "good day", "bad day", "works", "wins"):
            assert word not in text.lower(), word
    above = dataclasses.replace(_day(), lots=tuple(dataclasses.replace(r, recorded_net=(r.central or 0.0) + 50.0)
                                                   for r in _day().lots))
    below = dataclasses.replace(_day(), lots=tuple(dataclasses.replace(r, recorded_net=(r.central or 0.0) - 50.0)
                                                   for r in _day().lots))
    assert "above the modelled null" in " ".join(fp.render_lines(above)) and "below the modelled null" in " ".join(fp.render_lines(below))


def test_the_range_was_a_point():
    """The printed range is the lowest and highest of the four variants over the day's lots, and the central figure is inside it."""
    day = _day()
    low, high = day.range
    assert low < high, "a range, not a point"
    assert low <= day.null_sum <= high
    assert set(day.variant_sums) == {name for name, *_ in fp.VARIANTS} and len(fp.VARIANTS) == 4
    assert min(day.variant_sums.values()) == low and max(day.variant_sums.values()) == high
    for r in day.lots:
        assert r.low <= r.central <= r.high and r.low < r.high


def test_a_hand_sale_was_called_a_loss_against_the_rule():
    day = _day()
    text = "\n".join(fp.render_lines(day))
    assert "sold by hand" in text.lower() or "by hand" in text
    hand = next(r for r in day.lots if r.hand_sale)
    assert hand.occ_symbol == PUT and "by hand" in fp._lot_row(hand)
    assert "not called a loss against the rule" in text.replace("\n", " ") or "is not called a loss against the rule" in text


def test_a_lot_with_no_entry_state_was_printed_as_zero():
    """A lot with no null is "no null: <why>" in its row and is in NEITHER sum; the day says how many were left out."""
    lots = [_lot(), _lot(entry=None, why="no entry state (the newest usable book row is 4 min old at the fill, over 120 s)", net=-90.0)]
    day = fp.build_day(DAY, lots, target=0.15, stop=0.20, flatten_at=FLATTEN)
    assert len(day.counted) == 1 and day.recorded_sum == pytest.approx(-25.0)
    rows = [line for line in fp.render_lines(day) if line.startswith("| modelled |")]
    assert any("no null: no entry state" in row for row in rows)
    assert "1 lot(s) are left out of both sums" in "\n".join(fp.render_lines(day))
    empty = fp.build_day(DAY, [], target=0.15, stop=0.20, flatten_at=FLATTEN)
    assert "No closed `long_term` lot today" in "\n".join(fp.render_lines(empty))


def test_a_lot_without_fees_got_a_null():
    res = fp.compute_lot(_lot(fees=None), target=0.15, stop=0.20, flatten_at=FLATTEN)
    assert not res.known and "fees" in res.why
    late = fp.compute_lot(_lot(), target=0.15, stop=0.20, flatten_at=FILL - dt.timedelta(minutes=1))
    assert not late.known and "flatten" in late.why
    bad = fp.compute_lot(_lot(occ="NOT-AN-OCC"), target=0.15, stop=0.20, flatten_at=FLATTEN)
    assert not bad.known and "symbol" in bad.why


def test_a_failure_in_the_null_took_the_day_record_down(monkeypatch):
    """A model that fails for one lot is an unknown lot with the cause; it never stops the others or the record."""
    real = fp.compute_lot

    def flaky(lot, **kw):
        if lot.occ_symbol == PUT:
            raise RuntimeError("model blew up")
        return real(lot, **kw)

    monkeypatch.setattr(fp, "compute_lot", flaky)
    day = _day()
    by = {r.occ_symbol: r for r in day.lots}
    assert by[OCC].known and not by[PUT].known and "RuntimeError" in by[PUT].why


def test_a_failure_in_the_null_took_the_day_file_down(monkeypatch, tmp_path):
    """End to end: the script's wrapper turns a failure of the whole null into a note, and the day file is still written."""
    from tests.eod_review_fixture import fixture_log, make_ledger, seed
    from tests.test_daily_rule_review_script import CLOCK, _fill
    from tests.test_daily_rule_review_script import _book as book_fixture
    from tests.test_daily_rule_review_script import _script as real_script
    data = tmp_path / "data"
    data.mkdir()
    seed(make_ledger(data / "tbot.sqlite3"), _fill)
    book_fixture(data)
    script = real_script()

    def boom(*a, **k):
        raise RuntimeError("the null blew up")

    monkeypatch.setattr(script.fp, "build_day", boom)
    rc = script.main(["--data-dir", str(data), "--log", str(fixture_log(tmp_path))], now=CLOCK)
    assert rc == 0
    day = json.loads((data / "rules-daily" / "2026-11-20.json").read_text())
    assert day["fair_price"] is None or day["fair_price"]["lots"] == []
    md = (data / "rules-daily" / "2026-11-20.md").read_text()
    assert "## 1d. Paper lots against a fair-price null (modelled)" in md


def test_a_day_file_before_this_build_broke_the_trend_line():
    """A day file with no ``fair_price`` key (written before this build) reads "no record"; days with a record sum."""
    first = dt.date(2026, 11, 19)
    records = {dt.date(2026, 11, 19): {"day": "2026-11-19"},
               dt.date(2026, 11, 20): None,
               dt.date(2026, 11, 23): {"fair_price": {"day": {"recorded_sum": -100.0, "null_sum": -60.0}}}}
    lines = fp.trend_lines(dt.date(2026, 11, 24), records, first)
    assert lines[0].endswith("no record") and lines[1].endswith("no record")
    assert "recorded minus null -$40.00" in lines[2]
    assert "sum over 1 day(s) with a record" in lines[3]
    assert fp.trend_lines(dt.date(2026, 11, 19), records, first) == ()
    odd = fp.trend_lines(dt.date(2026, 11, 24), {dt.date(2026, 11, 23): {"fair_price": {"day": {"recorded_sum": "x"}}}}, first)
    assert odd == ("Mon 23 Nov: no record",)


def test_the_json_key_was_not_additive():
    """``fair_price`` is one new key; the record's other keys are what they were."""
    from tbot.research import rule_review as rr
    from tests.test_daily_review_money_fix_round import DAY as RDAY
    from tests.test_daily_review_money_fix_round import WINDOW
    from tests.test_daily_review_money_fix_round import _row as drive_row
    practice = rr.window_practice([drive_row(RDAY, 10, 0, pnl=-20.0, rid=1)], WINDOW)
    lock = rr.profit_lock(practice, "opening_drive", WINDOW)
    drive = rec.StrategyDay("opening_drive", practice[("opening_drive", RDAY)], (), rr.NoStep("opening_drive", "keep"), None,
                            rec.default_window(practice, "opening_drive", WINDOW), lock, lock.sample)
    base = rec.DayRecord(day=RDAY, generated_at=dt.datetime(2026, 11, 23, 17, 20, tzinfo=ET), finality=rr.Finality(True, ()),
                         quality_text="q", sessions=tuple(WINDOW), strategies=(drive,), ledger=(), verdicts={})
    without = rec.record_json(base)
    withit = rec.record_json(dataclasses.replace(base, fair_price=_day()))
    assert without["fair_price"] is None and set(withit) == set(without)
    assert {k: v for k, v in withit.items() if k != "fair_price"} == {k: v for k, v in without.items() if k != "fair_price"}
    assert withit["fair_price"]["basis"] == "modelled" and len(withit["fair_price"]["lots"]) == 2
    md = rec.render_markdown(dataclasses.replace(base, fair_price=_day()))
    assert "## 1d. Paper lots against a fair-price null (modelled)" in md and md.index("## 1d.") < md.index("## 2.")
    none_md = rec.render_markdown(base)
    assert "The fair-price null was not built for this record (unknown, not zero)." in none_md


# ------------------------------------------------------------------------------------------------ realised drift
def test_the_realised_drift_mixed_in_the_models_spot():
    """The realised drift is from the final bars alone: the last bar that ENDED at or before each instant, never the model's
    spot, and unknown (not zero) when a bar is missing or too old."""
    base = dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET)
    closes = [(base + dt.timedelta(minutes=i), 100.0 + i) for i in range(0, 61)]
    entered = base + dt.timedelta(minutes=5, seconds=20)          # the bar of 10:04 has ended; its close is 104
    until = base + dt.timedelta(minutes=45)                       # the bar of 10:44 ended at 10:45? no: ends 10:45 > 10:45? equal
    got = fp.realised_drift(closes, side=1, entered_at=entered, until=until)
    assert got == pytest.approx((144.0 / 104.0 - 1.0) * 100.0), got
    assert fp.realised_drift([], side=1, entered_at=entered, until=until) is None
    assert fp.realised_drift(closes, side=1, entered_at=entered, until=None) is None
    assert fp.realised_drift(closes[:10], side=1, entered_at=entered, until=until) is None, "the last bar is 36 minutes old"
    assert fp.realised_drift(closes, side=1, entered_at=entered.replace(tzinfo=None), until=until) is None


def test_the_flatten_drift_was_measured_to_the_close_of_the_1539_bar():
    """To 15:40 means the bar stamped 15:39 (it ends at 15:40), not 15:40's."""
    start = dt.datetime(2026, 11, 23, 10, 0, tzinfo=ET)
    closes = [(dt.datetime(2026, 11, 23, 9, 30, tzinfo=ET) + dt.timedelta(minutes=i), 400.0 + (1 if i < 370 else 50)) for i in range(0, 390)]
    flat = fp.realised_drift(closes, side=1, entered_at=start, until=FLATTEN)
    assert flat == pytest.approx(0.0), "the 15:40 bar (close 450) is not read"
    after = fp.realised_drift(closes, side=1, entered_at=start, until=FLATTEN + dt.timedelta(minutes=1))
    assert after == pytest.approx(49.0 / 401.0 * 100.0)


# ------------------------------------------------------------------------------------------------ not loaded by the bot
def test_the_null_module_was_loaded_by_the_bot():
    """A fresh interpreter that imports the application loads neither the null nor the review that prints it."""
    code = ("import sys, tbot.app, tbot.web.api\n"
            "mods = ('tbot.research.fair_price_null', 'tbot.research.rule_review_record', 'tbot.research.rule_review')\n"
            "print(','.join(m for m in mods if m in sys.modules))\n")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ROOT, check=True)
    assert out.stdout.strip() == "", out.stdout
