"""DEFAULT-BAND replay: what the opening drive's rich-expiry skip does to one recorded book.

Read-only and offline. It reads ONE recorded Webull chain (a parquet copy of the book the bot saw at
10:47 ET on 14 Oct 2026, spot 368.88), runs the bot's own ``assess_volatility`` on it with a
daily-closes series CALIBRATED so that the bot's own ``realised_vol`` reads the 21-day figure the
operator saw (29.3%), and asks ``select_contract`` for the contract the drive would take on an up
move (a call) and on a down move (a put), under whatever default configuration the tree on the import
path ships. Run it once per tree::

    TBOT_SRC=<git archive ac71dd1 src>/src python scripts/default_band_replay.py --book b.parquet
    python scripts/default_band_replay.py --book b.parquet            # this checkout

(``TBOT_SRC`` is put first on ``sys.path`` because a path with a colon cannot go through
``PYTHONPATH``.) ``HOME`` and ``TBOT_CHAIN_RATE_DIR`` should be scratch directories.

**What it measures and what it does not.** The book is real; the realised-volatility series is
SYNTHETIC (the book carries no daily closes), set once so the baseline reads 29.3%. It says what the
selection does on THAT book at THAT baseline. It says nothing about whether the contract it picks
wins: the record shows no edge, and admitting a trade is not predicting it.

Then a synthetic sweep on the same book: the realised baseline is moved so that the LEAST rich legal
expiry reads +9.5, +14.5, +20, +24.9, +25.1 and +26 points over it (every legal expiry over the old
band), and the pick at the tree's default band is printed for each. The boundary is inclusive and is
proved on binary-exact numbers in ``tests/test_default_band.py``, not here.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import math
import os
import statistics as st
import sys

if os.environ.get("TBOT_SRC"):
    sys.path.insert(0, os.environ["TBOT_SRC"])

import pandas as pd

import tbot
from tbot.compute.opening_drive import (
    MIN_DTE,
    DriveFilter,
    DriveReading,
    drive_funnel,
    select_contract,
)
from tbot.compute.volatility import assess_volatility, realised_vol
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET
from tbot.risk.cost_gate import friction_ceiling
from tbot.risk.exits import daily_decay_fraction

BAND = "opening_drive_rich_premium_max"


def _f(x):
    return float("nan") if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)


def _ts(x):
    return None if pd.isna(x) else pd.Timestamp(x).to_pydatetime()


def load_book(path: str) -> ChainSnapshot:
    df = pd.read_parquet(path)
    quotes = []
    for r in df.to_dict("records"):
        quotes.append(OptionQuote(
            occ_symbol=r["occ_symbol"], root=r["root"],
            expiry=dt.date.fromisoformat(str(r["expiry"])), right=r["right"],
            strike=float(r["strike"]), bid=_f(r["bid"]), ask=_f(r["ask"]),
            bid_size=None if pd.isna(r["bid_size"]) else float(r["bid_size"]),
            ask_size=None if pd.isna(r["ask_size"]) else float(r["ask_size"]),
            last=_f(r["last"]), volume=_f(r["volume"]), open_interest=_f(r["open_interest"]),
            iv=_f(r["iv"]), delta=_f(r["delta"]), gamma=_f(r["gamma"]), theta=_f(r["theta"]),
            vega=_f(r["vega"]), volume_known=bool(r["volume_known"]),
            open_interest_known=bool(r["open_interest_known"]), iv_known=bool(r["iv_known"]),
            vega_known=bool(r["vega_known"]), last_trade_at=_ts(r["last_trade_at"]),
            quoted_at=_ts(r["quoted_at"])))
    first = df.iloc[0]
    return ChainSnapshot(source="webull_chain", snapshot_ts=_ts(first["snapshot_ts"]),
                         ingest_ts=_ts(first["ingest_ts"]), spot=float(first["spot"]),
                         quotes=quotes, publisher_stamped=True, assumed_delay_s=0.0,
                         age_basis="measured_stamps")


def closes_for_realised(target: float, window: int = 21) -> list[float]:
    """``window + 1`` closes whose ``realised_vol`` (the bot's own function) reads ``target``.

    Log returns alternate +r, -r (eleven up, ten down); the population standard deviation is linear
    in r, so r is found by one division and then checked against the bot's own function.
    """
    signs = [1.0 if i % 2 == 0 else -1.0 for i in range(window)]
    unit = st.pstdev(signs) * math.sqrt(252)
    r = target / unit
    closes = [100.0]
    for s in signs:
        closes.append(closes[-1] * math.exp(s * r))
    got = realised_vol(closes, window)
    assert got is not None and abs(got - target) < 1e-9, (got, target)
    return closes


def describe_pick(q, vols, flt, cfg):
    v = vols.get(q.expiry)
    premium = None if v is None or v.premium is None else v.premium * 100.0
    decay = daily_decay_fraction(q.theta, q.mid)
    return (f"{q.occ_symbol} expiry {q.expiry} delta {q.delta:+.3f} bid/ask {q.bid:.2f}/{q.ask:.2f} "
            f"cost ${q.ask * 100:.0f} premium {premium:+.1f} pts friction "
            f"${q.round_trip_friction():.2f} decay/day "
            f"{'unreadable' if decay is None else f'{decay:.0%}'} spread "
            f"{q.spread_fraction:.1%}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True, help="the recorded chain, as a parquet file")
    ap.add_argument("--realised", type=float, default=0.293,
                    help="the 21-day realised volatility to calibrate the closes to")
    args = ap.parse_args()

    snap = load_book(args.book)
    at = snap.ingest_ts.astimezone(ET)
    asof = at.date()
    cfg = load_config({})
    closes = closes_for_realised(args.realised)
    print("tbot from:", tbot.__file__)
    print(f"book {at:%Y-%m-%d %H:%M:%S} ET  spot {snap.spot}  rows {len(snap.quotes)}")
    print(f"default {BAND} = {cfg.get(BAND)!r}   cost gate ceiling "
          f"${friction_ceiling(cfg).dollars:.2f}   max_cost_per_contract "
          f"${cfg['max_cost_per_contract']:.0f}   realised (the bot's realised_vol) "
          f"{realised_vol(closes, 21):.4f}")
    vols = assess_volatility(snap, asof, daily_closes=closes, max_dte=int(cfg.get("max_dte", 45)))
    print("\nper-expiry reading (premium = paid implied on the session clock - realised):")
    for e, v in sorted(vols.items()):
        legal = MIN_DTE <= (e - asof).days <= int(cfg.get("max_dte", 45))
        print(f"  {e} dte={v.dte:>2} {'legal' if legal else 'not legal':9s} "
              f"premium {v.premium * 100:+6.1f} pts  {v.richness.value}")

    for right, direction in (("C", "up"), ("P", "down")):
        reading = DriveReading(at=at, fires=True, in_window=True, direction=direction,
                               move=0.004, session_open=None, last=snap.spot, why="replay")
        flt = DriveFilter.build(reading, asof=asof, config=cfg, vols=vols, budget=None,
                                offered=None)
        # which expiries the band admits, and what each holds once the rich skip is lifted
        lifted = dataclasses.replace(flt, rich_band=9.99)
        print(f"\n== drive {direction} ({right}): band +{flt.rich_band * 100:g}, "
              f"budget ${flt.budget:.0f} ==")
        by_exp: dict[dt.date, list] = {}
        for q in snap.quotes:
            if not lifted.refusals(q):
                by_exp.setdefault(q.expiry, []).append(q)
        for e in sorted(by_exp):
            v = vols.get(e)
            prem = None if v is None or v.premium is None else v.premium
            verdict = ("no reading" if prem is None else
                       ("ADMITTED" if prem <= flt.rich_band or v.richness.value != "rich"
                        else "skipped as rich"))
            print(f"  {e} (dte {(e - asof).days}) holds {len(by_exp[e])} contract(s) that pass "
                  f"every other stage; premium "
                  f"{'n/a' if prem is None else f'{prem * 100:+.1f} pts'}: {verdict}")
        pick = select_contract(snap, reading, asof=asof, config=cfg, vols=vols)
        if pick is None:
            fn = drive_funnel(snap, reading, asof=asof, config=cfg, vols=vols)
            print("  select_contract -> NONE")
            print("  funnel:", fn.sentence(1000) if fn else None)
        else:
            print("  select_contract ->", describe_pick(pick, vols, flt, cfg))
            print(f"  refusals of the pick: {flt.refusals(pick, limit=12)}")

    print("\n== synthetic sweep: the least rich legal expiry moved to +P points over realised ==")
    raw = assess_volatility(snap, asof, daily_closes=None,
                            max_dte=int(cfg.get("max_dte", 45)))
    paid = {e: v.paid_on_session_clock for e, v in raw.items()
            if MIN_DTE <= (e - asof).days <= int(cfg.get("max_dte", 45))
            and v.paid_on_session_clock is not None
            and math.isfinite(v.paid_on_session_clock)}
    order = sorted(paid, key=lambda e: (paid[e], e))
    reading = DriveReading(at=at, fires=True, in_window=True, direction="up", move=0.004,
                           session_open=None, last=snap.spot, why="replay")
    for points in (9.5, 14.5, 20.0, 24.9, 25.1, 26.0):
        realised = paid[order[0]] - points / 100.0
        swept = {e: dataclasses.replace(v, realised=realised) for e, v in raw.items()}
        pick = select_contract(snap, reading, asof=asof, config=cfg, vols=swept)
        admitted = [e for e in order if swept[e].premium <= cfg.get(BAND, 0.05)]
        print(f"  least rich +{points:5.1f}: band +{float(cfg.get(BAND, 0.05)) * 100:g} admits "
              f"{len(admitted)} of {len(order)} legal expiries; pick -> "
              f"{'NONE' if pick is None else pick.occ_symbol}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
