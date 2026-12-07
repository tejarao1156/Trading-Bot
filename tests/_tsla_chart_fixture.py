"""A hand-built payload of the Tesla chart route, in the shape of section 3.4 of the chart plan's delta (7 Dec 2026).

Builder A's golden fixture (`tests/fixtures/tsla_chart_payload_2026_12_07.json`, made by the real server builder) did not exist
when part P1 was written. Until it does, the tests run on this hand fixture; `load_payload()` prefers the golden file the day it
appears, so the page tests then run on the server's own output. The hand fixture is made by `build_payload()` (deterministic, no
random number) and is committed as `tsla_chart_payload_hand_2026_12_07.json`: `tests/test_tsla_chart_pure_block.py` checks that
the two are equal.

The tape: Mon 7 Dec 2026, a full session (09:30 to 16:00 ET, UTC-5), the newest final 1-minute bar ends 10:42. It holds one flat-
filled minute, one bar the rule had no bar for, gaps in MACD and in the histogram, a 15-minute series with a short warm-up, and a
30-minute series that is not available (warm-up). The gate marks hold every kind; the fills hold a buy, a sell with a net, and a
sell with no net.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import math
from pathlib import Path

HERE = Path(__file__).parent / "fixtures"
HAND = HERE / "tsla_chart_payload_hand_2026_12_07.json"
GOLDEN = HERE / "tsla_chart_payload_2026_12_07.json"
ET = dt.timezone(dt.timedelta(hours=-5))
OPEN = dt.datetime(2026, 12, 7, 9, 30, tzinfo=ET)
CLOSE = dt.datetime(2026, 12, 7, 16, 0, tzinfo=ET)
NEWEST = dt.datetime(2026, 12, 7, 10, 42, tzinfo=ET)


def iso(t: dt.datetime) -> str:
    return t.isoformat()


def _minute_bars() -> list[dict]:
    bars, prev, cum_pv, cum_v = [], 430.00, 0.0, 0.0
    n = int((NEWEST - OPEN).total_seconds() // 60)
    for j in range(n):
        c = round(430.0 + 0.9 * math.sin(j / 9.0) + 0.012 * j, 2)
        h, lo = round(max(prev, c) + 0.08, 2), round(min(prev, c) - 0.07, 2)
        cum_pv += c * 100
        cum_v += 100
        bars.append({"end": OPEN + dt.timedelta(minutes=j + 1), "o": prev, "h": h, "l": lo, "c": c,
                     "vwap": round(cum_pv / cum_v, 2)})
        prev = c
    return bars


def _series(k: int, mins: list[dict]) -> dict:
    nb = len(mins) // k
    rows = []
    for b in range(nb):
        chunk = mins[b * k:(b + 1) * k]
        rows.append({"end": chunk[-1]["end"], "o": chunk[0]["o"], "h": max(x["h"] for x in chunk),
                     "l": min(x["l"] for x in chunk), "c": chunk[-1]["c"], "vwap": chunk[-1]["vwap"]})
    return {"rows": rows}


def _timeframe(k: int, mins: list[dict], *, warm: int, in_rule: bool) -> dict:
    rows = _series(k, mins)["rows"]
    n = len(rows)
    macd, signal, hist, rsi = [], [], [], []
    for j in range(n):
        if j < warm:
            macd.append(None), signal.append(None), hist.append(None), rsi.append(None)
            continue
        m = round(0.35 * math.sin(j / 5.0) + 0.02 * j / k, 3)
        s = round(m - 0.05 * math.cos(j / 4.0), 3)
        macd.append(m), signal.append(s), hist.append(round(m - s, 3))
        rsi.append(round(50 + 15 * math.sin(j / 7.0), 1))
    if k == 1 and n > 40:
        hist[40] = None  # a gap in the middle of a line
    filled = [0] * n
    had = [True] * n
    if k == 1 and n > 55:
        filled[10], had[10] = 1, False   # a flat-filled minute: the rule had no bar there
        had[55] = False                   # a bucket whose last minute was a hole
    if k == 5:
        filled[2], had[2] = 2, False
    last = n - 1
    prev = last - 1
    now = {"end": iso(rows[last]["end"]), "close": rows[last]["c"], "vwap": rows[last]["vwap"], "macd": macd[last],
           "signal": signal[last], "hist": hist[last], "rsi": rsi[last],
           "prev": {"hist": hist[prev], "rsi": rsi[prev]},
           "change": {"hist": None if hist[last] is None or hist[prev] is None else round(hist[last] - hist[prev], 3),
                      "rsi": None if rsi[last] is None or rsi[prev] is None else round(rsi[last] - rsi[prev], 1)},
           "checks": {"above_open": True, "above_vwap": rows[last]["c"] > rows[last]["vwap"], "macd": hist[last] is not None and hist[last] > 0,
                      "rsi_ok": rsi[last] is not None and rsi[last] > 50} if in_rule else None}
    return {"k": k, "in_rule": in_rule, "available": True, "why": None,
            "warmup": {"have": 180 + n - warm, "need": 180} if warm else None,
            "end": [iso(r["end"]) for r in rows], "o": [r["o"] for r in rows], "h": [r["h"] for r in rows],
            "l": [r["l"] for r in rows], "c": [r["c"] for r in rows], "filled": filled, "vwap": [r["vwap"] for r in rows],
            "macd": macd, "signal": signal, "hist": hist, "rsi": rsi, "rule_had_bar": had, "now": now}


def build_payload() -> dict:
    mins = _minute_bars()
    tfs = {"1": _timeframe(1, mins, warm=0, in_rule=True), "5": _timeframe(5, mins, warm=0, in_rule=True),
           "10": _timeframe(10, mins, warm=0, in_rule=False), "15": _timeframe(15, mins, warm=3, in_rule=True)}
    tfs["30"] = {"k": 30, "in_rule": False, "available": False, "why": "warm-up: 8 of 180 bars",
                 "warmup": {"have": 8, "need": 180}, "end": [], "o": [], "h": [], "l": [], "c": [], "filled": [],
                 "vwap": [], "macd": [], "signal": [], "hist": [], "rsi": [], "rule_had_bar": [], "now": None}
    marks = []
    kinds = ["check", "check", "calm", "no_side", "window", "check", "data", "check", "pass", "check", "bought", "check",
             "data", "check", "fault", "check", "check", "calm", "check", "check"]
    for i, kd in enumerate(kinds):
        t = OPEN + dt.timedelta(minutes=20 + 2 * i + 1)
        marks.append({"at": iso(t + dt.timedelta(seconds=7)), "t": t.strftime("%H:%M"), "code": f"{kd}_code_{i}",
                      "kind": kd, "words": f"the 5-minute MACD is against the side ({kd})", "side": "call"})
    marks.append({"at": iso(NEWEST + dt.timedelta(seconds=40)), "t": None, "code": "bars_off", "kind": "data",
                  "words": "no bars at the last cycle", "side": None})
    return {
        "available": True, "why": None, "note": None,
        "session": {"date": "2026-12-07", "open": iso(OPEN), "close": iso(CLOSE), "in_session": True},
        "tape_at": iso(NEWEST + dt.timedelta(seconds=38)), "tape_age_s": 38.0, "newest_bar_end": iso(NEWEST),
        "newest_bar_age_s": 38.0, "stale": False, "stale_why": None,
        "cycle_at": iso(NEWEST + dt.timedelta(seconds=40)), "cycle_age_s": 36.0, "cycle_seconds": 60,
        "open_px": mins[0]["o"], "trigger_up": round(mins[0]["o"] * 1.0015, 2), "trigger_down": round(mins[0]["o"] * 0.9985, 2),
        "window": {"from": iso(OPEN + dt.timedelta(minutes=20)), "to": iso(CLOSE - dt.timedelta(minutes=30))},
        "a_signal": {"side": 1, "move": round(mins[-1]["c"] / mins[0]["o"] - 1, 6), "t": "10:42"},
        "inputs": {"available": True, "why": None, "d2": 0.012, "d5a": "normal", "r20": 0.0093, "r20_median": 0.0101,
                   "indicator_dates": ["2026-12-04"], "d5a_dates": ["2026-12-04"]},
        "verdict_now": {"reason": "tf5_fail:macd", "kind": "check", "words": "10:42: the 5-minute MACD is against the side, no buy",
                        "side": "call", "t": "10:42"},
        "timeframes": tfs,
        "gate": {"read": True, "why": None, "marks": marks, "counts": {"pass": 1, "check": 11, "data": 3, "fault": 1}, "last": marks[-1]},
        "fills": {"read": True, "why": None, "marks": [
            {"at": iso(OPEN + dt.timedelta(minutes=40, seconds=12)), "side": "buy", "price": 4.2, "occ": "TSLA261231C00440000",
             "contract_words": "TSLA 31 Dec 440 call", "reason": None, "rule": "t 10:09 call", "net": None},
            {"at": iso(OPEN + dt.timedelta(minutes=58, seconds=3)), "side": "sell", "price": 4.9, "occ": "TSLA261231C00440000",
             "contract_words": "TSLA 31 Dec 440 call", "reason": "long_term_target", "rule": None, "net": 62.5},
            {"at": iso(OPEN + dt.timedelta(minutes=66, seconds=30)), "side": "sell", "price": 3.1, "occ": "TSLA261231P00420000",
             "contract_words": "TSLA 31 Dec 420 put", "reason": "operator_manual", "rule": None, "net": None}]},
    }


def load_payload() -> dict:
    """The golden fixture of builder A when it exists, else the hand fixture. Always a fresh copy."""
    src = GOLDEN if GOLDEN.exists() else HAND
    return copy.deepcopy(json.loads(src.read_text(encoding="utf-8")))


if __name__ == "__main__":  # python -m tests._tsla_chart_fixture   (rewrites the hand fixture)
    HAND.write_text(json.dumps(build_payload(), indent=1, sort_keys=False) + "\n", encoding="utf-8")
