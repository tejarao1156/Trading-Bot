"""DEFAULT-BAND differential harness: two trees, one set of seeded surfaces, compare picks.

Read-only and offline. It builds ``--cases`` seeded random books and volatility surfaces (calls and
puts, 0-DTE, in-window and past-window expiries; readings absent, FAIR, in the old band, BETWEEN the
old band and the new one, past the new one, exactly on a band, and RICH-but-unreadable), selects
with ``tbot.compute.opening_drive.select_contract`` under several explicit bands AND under the
tree's own shipped default, and writes the picks as JSON. Run it once per tree, then compare::

    TBOT_SRC=<git archive ac71dd1 src>/src python scripts/default_band_differential.py dump base.json
    python scripts/default_band_differential.py dump head.json
    python scripts/default_band_differential.py compare base.json head.json

(``TBOT_SRC`` is put first on ``sys.path`` because a path with a colon cannot go through
``PYTHONPATH``.) The compare step asserts the two properties the change claims, and counts rather
than asserts the third:

* with the band set EXPLICITLY (0.05, 0.07, 0.09, 0.13, 0.25) the head selects exactly what the base
  selects, on every surface and both sides: nothing but the shipped default moved;
* with the shipped default (base 0.09, head 0.25) the picks differ ONLY on a surface where some legal
  expiry reads RICH with a finite premium over 0.09 and not over 0.25 (the band that moved);
* the other direction is counted: on how many of those surfaces the pick actually changed (an expiry
  between the two bands that holds nothing the account can buy moves nothing).
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import random
import sys
from types import SimpleNamespace

if os.environ.get("TBOT_SRC"):
    sys.path.insert(0, os.environ["TBOT_SRC"])

BAND = "opening_drive_rich_premium_max"
DAY = dt.date(2026, 9, 8)
OFFSETS = [0, 1, 2, 3, 5, 9, 16, 30, 44, 45, 46, 60]
EXPLICIT = [0.05, 0.07, 0.09, 0.13, 0.25]
OLD, NEW = 0.09, 0.25


def _scene(rng, mk_quote, mk_vol, stub):
    quotes, vols = [], {}
    for off in rng.sample(OFFSETS, rng.randint(1, 6)):
        expiry = DAY + dt.timedelta(days=off)
        for right in ("C", "P"):
            for k in range(rng.randint(0, 2)):
                quotes.append(mk_quote(
                    right, expiry, 380.0 + 5 * k + (0 if right == "C" else 1),
                    rng.choice((0.12, 0.2, 0.3, 0.4, 0.6)), rng.choice((0.4, 0.8, 1.0, 1.5))))
        kind = rng.choice(("none", "fair", "inband", "between", "between", "between", "over",
                           "edge", "unreadable"))
        if kind == "fair":
            vols[expiry] = mk_vol(expiry, rng.uniform(-0.15, 0.045))
        elif kind == "inband":
            vols[expiry] = mk_vol(expiry, rng.uniform(0.0501, 0.0899))
        elif kind == "between":
            vols[expiry] = mk_vol(expiry, rng.uniform(0.0905, 0.2495))
        elif kind == "over":
            vols[expiry] = mk_vol(expiry, rng.uniform(0.2505, 0.45))
        elif kind == "edge":
            vols[expiry] = mk_vol(expiry, rng.choice((0.05, 0.0900001, 0.09, 0.0899999, 0.13,
                                                      0.2499999, 0.25, 0.2500001)))
        elif kind == "unreadable":
            vols[expiry] = stub(rng.choice((None, float("nan"), float("inf"))))
    if not quotes:
        quotes.append(mk_quote("C", DAY + dt.timedelta(days=2), 380.0, 0.3, 1.0))
    return quotes, vols


def dump(out_path: str, cases: int) -> None:
    from tbot.compute.opening_drive import MIN_DTE, DriveReading, select_contract
    from tbot.compute.volatility import Richness, VolReading
    from tbot.config import load_config
    from tbot.data.chain import ChainSnapshot, OptionQuote
    from tbot.market_calendar import ET

    def mk_quote(right, expiry, strike, delta, mid):
        return OptionQuote(
            occ_symbol=f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}", root="TSLA",
            expiry=expiry, right=right, strike=strike, bid=round(mid - 0.01, 2),
            ask=round(mid + 0.01, 2), bid_size=50, ask_size=50, last=mid, volume=8000.0,
            open_interest=5000.0, iv=0.45, delta=delta if right == "C" else -delta, gamma=0.01,
            theta=-0.20, vega=0.20)

    def mk_vol(expiry, premium):
        return VolReading(expiry=expiry, dte=(expiry - DAY).days, implied=0.287 + premium,
                          realised=0.287, contracts=40)

    def stub(premium):
        return SimpleNamespace(richness=Richness.RICH, premium=premium)

    at = dt.datetime(2026, 9, 8, 9, 46, tzinfo=ET)
    rng = random.Random(1016)
    shipped = load_config({})
    rows = []
    for i in range(cases):
        quotes, vols = _scene(rng, mk_quote, mk_vol, stub)
        snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=at, ingest_ts=at, spot=400.0,
                             quotes=quotes, publisher_stamped=True)
        legal = sorted({q.expiry for q in quotes
                        if MIN_DTE <= (q.expiry - DAY).days <= int(shipped.get("max_dte", 45))})
        picks = {}
        for label, cfg in [("default", shipped)] + [
                (f"{b}", {**shipped, BAND: b}) for b in EXPLICIT]:
            for direction in ("up", "down"):
                reading = DriveReading(at=at, fires=True, in_window=True, direction=direction,
                                       move=0.0042, session_open=400.0, last=401.68, why="fired")
                q = select_contract(snap, reading, asof=DAY, config=cfg, vols=vols)
                picks[f"{label}|{direction}"] = None if q is None else q.occ_symbol
        # The skip's verdict per legal expiry, restated from the surface alone: is this expiry's
        # reading RICH with a finite premium strictly between the old band and the new one?
        moved = []
        for e in legal:
            r = vols.get(e)
            if r is None or r.richness is not Richness.RICH:
                moved.append(False)
                continue
            p = r.premium
            moved.append(bool(isinstance(p, float) and math.isfinite(p) and OLD < p <= NEW))
        rows.append({"i": i, "legal": len(legal), "between": moved, "picks": picks})
    default_band = shipped.get(BAND)
    with open(out_path, "w") as fh:
        json.dump({"tbot": os.path.dirname(sys.modules["tbot"].__file__),
                   "default_band": default_band, "rows": rows}, fh)
    print(f"wrote {len(rows)} cases to {out_path} from {sys.modules['tbot'].__file__} "
          f"(shipped band {default_band!r})")


def compare(base_path: str, head_path: str) -> int:
    with open(base_path) as fh:
        base = json.load(fh)
    with open(head_path) as fh:
        head = json.load(fh)
    assert len(base["rows"]) == len(head["rows"])
    failures = []
    explicit_checked = explicit_same = 0
    default_same_no_moved = default_checked_no_moved = 0
    surfaces_with_moved = changed = unchanged_with_moved = 0
    own_default_consistent = 0
    for b, h in zip(base["rows"], head["rows"], strict=True):
        assert b["i"] == h["i"] and b["between"] == h["between"] and b["legal"] == h["legal"]
        # (a) every explicit band: identical picks
        for band in EXPLICIT:
            for direction in ("up", "down"):
                key = f"{band}|{direction}"
                explicit_checked += 1
                if b["picks"][key] == h["picks"][key]:
                    explicit_same += 1
                else:
                    failures.append(("explicit band must equal base", b["i"], key))
        # each tree's shipped default is its own explicit band
        for direction in ("up", "down"):
            if (b["picks"][f"default|{direction}"] != b["picks"][f"{base['default_band']}|{direction}"]
                    or h["picks"][f"default|{direction}"] != h["picks"][f"{head['default_band']}|{direction}"]):
                failures.append(("a tree's default is not its own explicit band", b["i"], direction))
            else:
                own_default_consistent += 1
        # (b) the shipped defaults: differ only where an expiry lies between the two bands
        any_moved = any(b["between"])
        for direction in ("up", "down"):
            key = f"default|{direction}"
            differs = b["picks"][key] != h["picks"][key]
            if any_moved:
                if differs:
                    changed += 1
                else:
                    unchanged_with_moved += 1
            else:
                default_checked_no_moved += 1
                if differs:
                    failures.append(("a default pick differs with no expiry between the bands",
                                     b["i"], key))
                else:
                    default_same_no_moved += 1
        surfaces_with_moved += 1 if any_moved else 0
    n = len(base["rows"])
    print(f"cases={n} base={base['tbot']} (shipped band {base['default_band']!r}) "
          f"head={head['tbot']} (shipped band {head['default_band']!r})")
    print(f"  explicit bands {EXPLICIT}: {explicit_same}/{explicit_checked} picks identical to base")
    print(f"  each tree's shipped default equals its own explicit band: "
          f"{own_default_consistent}/{2 * n}")
    print(f"  surfaces with a legal expiry reading between +{OLD * 100:g} and +{NEW * 100:g}: "
          f"{surfaces_with_moved}/{n}")
    print(f"    default picks that CHANGED there: {changed}; unchanged there: "
          f"{unchanged_with_moved} (an expiry in between that holds nothing buyable, or a later "
          f"one that was already chosen)")
    print(f"  surfaces with NO legal expiry between the bands: {default_same_no_moved}/"
          f"{default_checked_no_moved} default picks identical to base")
    for f in failures[:10]:
        print("  FAIL", f)
    return 1 if failures else 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "dump":
        dump(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 2500)
    elif cmd == "compare":
        sys.exit(compare(sys.argv[2], sys.argv[3]))
    else:
        print(__doc__)
        sys.exit(2)
